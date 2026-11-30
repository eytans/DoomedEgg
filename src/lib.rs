pub mod cli_runner;
pub mod heatmap_viz;

use egglog::{
    ast::{Expr, Literal},
    CommandOutput, EGraph, Error, UserDefinedCommand,
};
use std::collections::{HashMap, VecDeque};
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

pub const SCREEN_WIDTH: usize = 640;
pub const SCREEN_HEIGHT: usize = 400;
pub const SCREEN_PIXELS: usize = SCREEN_WIDTH * SCREEN_HEIGHT;
pub const DG_SCREENBUFFER_PTR_ADDR: i64 = 0x810a23d0;
pub const KEY_QUEUE_ADDR: i64 = 0x800a19b0;
pub const KEY_QUEUE_WRITE_IDX_ADDR: i64 = 0x810a23d8;
pub const ECALL_YIELD_PC: i64 = -99;

// Known DOOM DG_* ECALL PCs from doomgeneric_riscv.asm
pub const PC_DG_INIT: i64 = 0x8003aa34;
pub const PC_DG_DRAW_FRAME: i64 = 0x8003aa40;
pub const PC_DG_SLEEP_MS: i64 = 0x8003aa4c;
pub const PC_DG_GET_TICKS_MS: i64 = 0x8003aa58;
pub const PC_DG_GET_KEY: i64 = 0x8003aa64;
pub const PC_DG_SET_WINDOW_TITLE: i64 = 0x8003aaac;

/// Read a single 32-bit word from the sparse `(function data (i64) i64 :default 0)` table in O(1).
pub fn read_word(egraph: &EGraph, addr: i64) -> u32 {
    let aligned = addr & !3;
    let key = egraph.base_to_value::<i64>(aligned);
    egraph
        .lookup_function("data", &[key])
        .map(|v| egraph.eval_i64(v) as u32)
        .unwrap_or(0)
}

/// Read a single byte from `(data addr)` in O(1).
pub fn read_byte(egraph: &EGraph, addr: i64) -> u8 {
    let word = read_word(egraph, addr);
    let shift = ((addr & 3) * 8) as u32;
    ((word >> shift) & 0xFF) as u8
}

/// Read a null-terminated C string from `(data addr)`.
pub fn read_c_string(egraph: &EGraph, addr: i64, max_len: usize) -> String {
    let mut bytes = Vec::new();
    for i in 0..max_len {
        let b = read_byte(egraph, addr + i as i64);
        if b == 0 {
            break;
        }
        bytes.push(b);
    }
    String::from_utf8_lossy(&bytes).into_owned()
}

/// Read `len` raw bytes from `(data addr)`.
pub fn read_bytes(egraph: &EGraph, addr: i64, len: usize) -> Vec<u8> {
    let mut out = Vec::with_capacity(len);
    for i in 0..len {
        out.push(read_byte(egraph, addr + i as i64));
    }
    out
}

/// Write raw bytes into `(data addr)` using a single bulk flush.
pub fn write_bytes(egraph: &mut EGraph, addr: i64, bytes: &[u8]) -> Result<(), Error> {
    if bytes.is_empty() {
        return Ok(());
    }
    let start_aligned = addr & !3;
    let end_aligned = (addr + bytes.len() as i64 - 1) & !3;
    let mut words: HashMap<i64, u32> = HashMap::new();

    // Load boundary words if unaligned
    if (addr & 3) != 0 {
        words.insert(start_aligned, read_word(egraph, start_aligned));
    }
    if ((addr + bytes.len() as i64) & 3) != 0 {
        words
            .entry(end_aligned)
            .or_insert_with(|| read_word(egraph, end_aligned));
    }

    for (i, &b) in bytes.iter().enumerate() {
        let cur = addr + i as i64;
        let aligned = cur & !3;
        let shift = ((cur & 3) * 8) as u32;
        let w = words
            .entry(aligned)
            .or_insert_with(|| read_word(egraph, aligned));
        *w = (*w & !(0xFFu32 << shift)) | ((b as u32) << shift);
    }

    let pairs: Vec<(i64, i64)> = words.into_iter().map(|(k, v)| (k, v as i64)).collect();
    egraph.bulk_set_i64("data", &pairs)
}

/// Read a register value `(reg r)` in O(1).
pub fn read_reg(egraph: &EGraph, r: i64) -> u32 {
    if r == 0 {
        return 0;
    }
    let key = egraph.base_to_value::<i64>(r);
    egraph
        .lookup_function("reg", &[key])
        .map(|v| egraph.eval_i64(v) as u32)
        .unwrap_or(0)
}

/// Read the current `(pc)` in O(1).
pub fn read_pc(egraph: &EGraph) -> Option<i64> {
    egraph
        .lookup_function("pc", &[])
        .map(|v| egraph.eval_i64(v))
}

/// Push a DOOM key code directly into DOOM's `s_KeyQueue` ring buffer in RAM.
pub fn push_doom_key(egraph: &mut EGraph, doom_key: u8) -> Result<(), Error> {
    let write_idx = read_word(egraph, KEY_QUEUE_WRITE_IDX_ADDR) as i64;
    let next_idx = (write_idx + 1) & 15;
    write_bytes(egraph, KEY_QUEUE_ADDR + write_idx, &[doom_key])?;
    egraph.set_i64("data", &[KEY_QUEUE_WRITE_IDX_ADDR], next_idx)
}

/// Copy DOOM's 640x400 framebuffer out of `(data ...)` by linearly scanning live
/// rows of `data` once (dereferencing `DG_ScreenBuffer` at `0x810a23d0`). Returns
/// the number of non-zero pixels copied, or `None` if `DG_ScreenBuffer` is NULL.
pub fn copy_framebuffer_from_data(egraph: &EGraph, framebuffer: &mut [u32]) -> Option<usize> {
    let fb_start_u32 = read_word(egraph, DG_SCREENBUFFER_PTR_ADDR);
    if fb_start_u32 == 0 {
        return None;
    }
    let len = framebuffer.len().min(SCREEN_PIXELS);
    framebuffer[..len].fill(0);
    let fb_start = fb_start_u32 as i64;
    let fb_end = fb_start + (len as i64) * 4;
    let mut non_zero = 0usize;
    let _ = egraph.for_each_row("data", |row| {
        if row.len() < 2 {
            return;
        }
        let addr = egraph.eval_i64(row[0]);
        if addr >= fb_start && addr < fb_end {
            let delta = addr - fb_start;
            if (delta & 3) == 0 {
                let px = egraph.eval_i64(row[1]) as u32;
                if px != 0 {
                    framebuffer[(delta >> 2) as usize] = px;
                    non_zero += 1;
                }
            }
        }
    });
    Some(non_zero)
}

/// Convert packed 0x00RRGGBB u32 pixels to tightly packed RGBA8 bytes for Iced / PNG output.
pub fn framebuffer_to_rgba_bytes(framebuffer: &[u32]) -> Vec<u8> {
    let mut rgba = vec![0u8; SCREEN_PIXELS * 4];
    for (i, &pixel_value) in framebuffer.iter().take(SCREEN_PIXELS).enumerate() {
        let off = i * 4;
        rgba[off] = ((pixel_value >> 16) & 0xFF) as u8;
        rgba[off + 1] = ((pixel_value >> 8) & 0xFF) as u8;
        rgba[off + 2] = (pixel_value & 0xFF) as u8;
        rgba[off + 3] = 255;
    }
    rgba
}

/// Fast direct binary `.degg` v2 loader: loads `riscv.egg` (1 unified rule) and
/// bulk-inserts all instructions into `imem` + sparse non-zero data words into `data`.
pub fn load_degg_into_egraph(
    egraph: &mut EGraph,
    riscv_egg_path: &str,
    degg_path: &str,
) -> Result<(usize, usize), Box<dyn std::error::Error>> {
    let riscv_src = fs::read_to_string(riscv_egg_path)?;
    egraph.parse_and_run_program(Some(riscv_egg_path.to_string()), &riscv_src)?;

    let bytes = fs::read(degg_path)?;
    if bytes.len() < 16 || &bytes[0..4] != b"DEGG" {
        return Err("Invalid .degg binary header".into());
    }
    let version = u32::from_le_bytes(bytes[4..8].try_into()?);
    if version != 2 {
        return Err(format!("Unsupported .degg version {} (expected 2)", version).into());
    }
    let num_instrs = u32::from_le_bytes(bytes[8..12].try_into()?) as usize;
    let num_data = u32::from_le_bytes(bytes[12..16].try_into()?) as usize;
    let expected_len = 16usize
        .checked_add(num_instrs.checked_mul(16).ok_or("num_instrs overflow")?)
        .and_then(|n| n.checked_add(num_data.checked_mul(16).ok_or("num_data overflow").ok()?))
        .ok_or("degg image size overflow")?;
    if bytes.len() != expected_len {
        return Err(format!(
            "Invalid .degg file size: got {} bytes, expected {}",
            bytes.len(),
            expected_len
        )
        .into());
    }

    let mut off = 16usize;
    let mut instr_pairs = Vec::with_capacity(num_instrs);
    for _ in 0..num_instrs {
        let addr = i64::from_le_bytes(bytes[off..off + 8].try_into()?);
        let val = i64::from_le_bytes(bytes[off + 8..off + 16].try_into()?);
        instr_pairs.push((addr, val));
        off += 16;
    }
    if !instr_pairs.is_empty() {
        egraph.bulk_set_i64("imem", &instr_pairs)?;
    }

    let mut data_pairs = Vec::with_capacity(num_data);
    for _ in 0..num_data {
        let addr = i64::from_le_bytes(bytes[off..off + 8].try_into()?);
        let val = i64::from_le_bytes(bytes[off + 8..off + 16].try_into()?);
        data_pairs.push((addr, val));
        off += 16;
    }
    if !data_pairs.is_empty() {
        egraph.bulk_set_i64("data", &data_pairs)?;
    }

    Ok((num_instrs, num_data))
}

/// Host syscall handler for DOOM (`DG_*` + libc `fopen`/`fread`/`fwrite`/`fseek`/`fclose`).
/// Intercepts `op-ecall` yields (`pc == -99`), services the syscall against the real
/// filesystem / stdout / framebuffer, and resumes execution at `ecall_pc + 4`.
pub struct SyscallHost {
    pub framebuffer: Arc<Mutex<Vec<u32>>>,
    pub wad_dirs: Vec<PathBuf>,
    pub files: HashMap<i32, File>,
    next_fd: i32,
    pub ticks_ms: i64,
    pub frame_count: u64,
    pub window_title: String,
    pub exited: bool,
    pub stdout_buf: String,
    pub echo_stdout: bool,
    pub start_time: Instant,
    pub key_queue: VecDeque<(bool, u8)>,
    pub total_steps: usize,
    last_frame_steps: usize,
}

impl SyscallHost {
    pub fn new(framebuffer: Arc<Mutex<Vec<u32>>>, wad_dirs: Vec<PathBuf>) -> Self {
        Self {
            framebuffer,
            wad_dirs,
            files: HashMap::new(),
            next_fd: 3,
            ticks_ms: 1000,
            frame_count: 0,
            window_title: "DoomedEgg".to_string(),
            exited: false,
            stdout_buf: String::new(),
            echo_stdout: true,
            start_time: Instant::now(),
            key_queue: VecDeque::new(),
            total_steps: 0,
            last_frame_steps: 0,
        }
    }

    pub fn push_key(&mut self, pressed: bool, key: u8) {
        self.key_queue.push_back((pressed, key));
    }

    fn resolve_file(&self, path: &str) -> Option<PathBuf> {
        let direct = Path::new(path);
        if direct.exists() {
            return Some(direct.to_path_buf());
        }
        let file_name = direct.file_name()?;
        for dir in &self.wad_dirs {
            let candidate = dir.join(file_name);
            if candidate.exists() {
                return Some(candidate);
            }
            // Case-insensitive match (e.g. DOOM1.WAD vs doom1.wad)
            if let Ok(entries) = fs::read_dir(dir) {
                let target_lower = file_name.to_string_lossy().to_lowercase();
                for entry in entries.flatten() {
                    if entry.file_name().to_string_lossy().to_lowercase() == target_lower {
                        return Some(entry.path());
                    }
                }
            }
        }
        None
    }

    /// Service a yielded ECALL (`pc == -99`) and advance `(pc)` to `ecall_pc + 4`.
    /// Returns `true` if a new framebuffer frame was drawn.
    pub fn handle_ecall(&mut self, egraph: &mut EGraph) -> Result<bool, Error> {
        let ecall_pc = egraph
            .lookup_function("ecall-pc", &[])
            .map(|v| egraph.eval_i64(v))
            .unwrap_or(0);
        let a0 = read_reg(egraph, 10) as i64;
        let a1 = read_reg(egraph, 11) as i64;
        let a2 = read_reg(egraph, 12) as i64;
        let a7 = read_reg(egraph, 17) as i64;

        let mut drew_frame = false;

        match ecall_pc {
            PC_DG_INIT => {
                if self.echo_stdout {
                    println!("[DoomedEgg] DG_Init()");
                }
            }
            PC_DG_DRAW_FRAME => {
                let mut fb = self.framebuffer.lock().unwrap();
                let non_zero = copy_framebuffer_from_data(egraph, &mut fb).unwrap_or(0);
                self.frame_count += 1;
                let delta_steps = self.total_steps.saturating_sub(self.last_frame_steps);
                self.last_frame_steps = self.total_steps;
                drew_frame = true;
                if self.echo_stdout {
                    println!(
                        "[DoomedEgg] DG_DrawFrame #{} ({} non-zero pixels, +{} steps, total {})",
                        self.frame_count, non_zero, delta_steps, self.total_steps
                    );
                }
            }
            PC_DG_SLEEP_MS => {
                self.ticks_ms = self.ticks_ms.wrapping_add(a0.max(1));
            }
            PC_DG_GET_TICKS_MS => {
                // Advance deterministic virtual clock cleanly (10 ms per poll, ~1 tic per frame)
                // so DOOM renders 1 smooth tic per frame without wall-clock catch-up bursts.
                self.ticks_ms = self.ticks_ms.wrapping_add(10);
                let t = self.ticks_ms & 0xFFFFFFFF;
                egraph.set_i64("reg", &[10], t)?;
            }
            PC_DG_GET_KEY => {
                if let Some((pressed, key)) = self.key_queue.pop_front() {
                    let p_word = if pressed { 1u32 } else { 0u32 };
                    write_bytes(egraph, a0, &p_word.to_le_bytes())?;
                    write_bytes(egraph, a1, &[key])?;
                    egraph.set_i64("reg", &[10], 1)?;
                } else {
                    egraph.set_i64("reg", &[10], 0)?;
                }
            }
            PC_DG_SET_WINDOW_TITLE => {
                self.window_title = read_c_string(egraph, a0, 256);
                if self.echo_stdout {
                    println!("[DoomedEgg] DG_SetWindowTitle({:?})", self.window_title);
                }
            }
            _ => {
                // Libc / generic ECALLs (or custom smoke-test ECALLs)
                match a7 {
                    // Syscall 1: fwrite(fd, buf, count) OR generic DG_DrawFrame (when fd == 0)
                    1 => {
                        if a0 == 0 && a1 == 0 && a2 == 0 {
                            let mut fb = self.framebuffer.lock().unwrap();
                            let _ = copy_framebuffer_from_data(egraph, &mut fb);
                            self.frame_count += 1;
                            drew_frame = true;
                        } else if a0 == 1 || a0 == 2 {
                            let count = (a2 as usize).min(65536);
                            let data = read_bytes(egraph, a1, count);
                            let text = String::from_utf8_lossy(&data);
                            self.stdout_buf.push_str(&text);
                            if self.echo_stdout {
                                print!("{}", text);
                                let _ = io::stdout().flush();
                            }
                            egraph.set_i64("reg", &[10], count as i64)?;
                        } else if let Some(file) = self.files.get_mut(&(a0 as i32)) {
                            let count = (a2 as usize).min(1 << 20);
                            let data = read_bytes(egraph, a1, count);
                            let written = file.write(&data).unwrap_or(0) as i64;
                            egraph.set_i64("reg", &[10], written)?;
                        } else {
                            egraph.set_i64("reg", &[10], 0xFFFFFFFF)?;
                        }
                    }
                    // Syscall 2: fread(fd, buf, count)
                    2 => {
                        if let Some(file) = self.files.get_mut(&(a0 as i32)) {
                            let count = (a2 as usize).min(1 << 22);
                            let mut buf = vec![0u8; count];
                            let n = file.read(&mut buf).unwrap_or(0);
                            write_bytes(egraph, a1, &buf[..n])?;
                            egraph.set_i64("reg", &[10], n as i64)?;
                        } else {
                            egraph.set_i64("reg", &[10], 0xFFFFFFFF)?;
                        }
                    }
                    // Syscall 3: fopen(path, flags)
                    3 => {
                        let path = read_c_string(egraph, a0, 512);
                        if let Some(resolved) = self.resolve_file(&path) {
                            match File::open(&resolved) {
                                Ok(file) => {
                                    let fd = self.next_fd;
                                    self.next_fd += 1;
                                    self.files.insert(fd, file);
                                    if self.echo_stdout {
                                        println!(
                                            "[DoomedEgg] fopen({:?}) -> fd {} ({})",
                                            path,
                                            fd,
                                            resolved.display()
                                        );
                                    }
                                    egraph.set_i64("reg", &[10], fd as i64)?;
                                }
                                Err(_) => {
                                    egraph.set_i64("reg", &[10], 0xFFFFFFFF)?;
                                }
                            }
                        } else {
                            if self.echo_stdout {
                                println!("[DoomedEgg] fopen({:?}) -> ENOENT", path);
                            }
                            egraph.set_i64("reg", &[10], 0xFFFFFFFF)?;
                        }
                    }
                    // Syscall 4: fclose(fd)
                    4 => {
                        self.files.remove(&(a0 as i32));
                        egraph.set_i64("reg", &[10], 0)?;
                    }
                    // Syscall 5: fseek(fd, offset, whence)
                    5 => {
                        if let Some(file) = self.files.get_mut(&(a0 as i32)) {
                            let off = (a1 as u32) as i32 as i64;
                            let seek_from = match a2 {
                                0 if off >= 0 => Some(SeekFrom::Start(off as u64)),
                                0 => None,
                                1 => Some(SeekFrom::Current(off)),
                                2 => Some(SeekFrom::End(off)),
                                _ => None,
                            };
                            let pos = seek_from
                                .and_then(|sf| file.seek(sf).ok())
                                .map(|p| (p as i64) & 0xFFFFFFFF)
                                .unwrap_or(0xFFFFFFFF);
                            egraph.set_i64("reg", &[10], pos)?;
                        } else {
                            egraph.set_i64("reg", &[10], 0xFFFFFFFF)?;
                        }
                    }
                    // Syscall 93 / 0x5d: exit(code)
                    93 => {
                        self.exited = true;
                        return Ok(false);
                    }
                    _ => {
                        egraph.set_i64("reg", &[10], 0)?;
                    }
                }
            }
        }

        // Advance PC past ECALL so execution resumes cleanly
        let next_pc = (ecall_pc + 4) & 0xFFFFFFFF;
        egraph.set_i64("pc", &[], next_pc)?;
        Ok(drew_frame)
    }

    /// Execute up to `max_steps` using depth-first rewriting (`run_ruleset_df`),
    /// transparently servicing ECALLs along the way. Returns `(steps_executed, frames_drawn)`.
    pub fn run_steps_df(
        &mut self,
        egraph: &mut EGraph,
        max_steps: usize,
    ) -> Result<(usize, u64), Error> {
        let mut total_steps = 0usize;
        let start_frames = self.frame_count;

        while total_steps < max_steps && !self.exited {
            let remaining = max_steps - total_steps;
            let ran = egraph.run_ruleset_df("", remaining)?;
            total_steps += ran;
            self.total_steps += ran;

            if read_pc(egraph) == Some(ECALL_YIELD_PC) {
                self.handle_ecall(egraph)?;
            } else if ran == 0 {
                // Halted (no instruction at current PC)
                break;
            }
        }

        Ok((total_steps, self.frame_count - start_frames))
    }
}

/// User-defined egglog `(draw "<table_name>")` command.
pub struct DrawCommand {
    pub framebuffer: Arc<Mutex<Vec<u32>>>,
}

impl DrawCommand {
    pub fn new(framebuffer: Arc<Mutex<Vec<u32>>>) -> Self {
        Self { framebuffer }
    }
}

impl UserDefinedCommand for DrawCommand {
    fn update(&self, egraph: &mut EGraph, args: &[Expr]) -> Result<Vec<CommandOutput>, Error> {
        let func_name = match args.first() {
            Some(Expr::Lit(_, Literal::String(s))) => s.to_string(),
            _ => {
                return Err(Error::BackendError(
                    "Expected string literal as first argument".into(),
                ))
            }
        };

        let mut framebuffer = self.framebuffer.lock().unwrap();

        if func_name == "data" {
            if let Some(non_zero) = copy_framebuffer_from_data(egraph, &mut framebuffer) {
                println!(
                    "Draw command executed (data O(1)) - {} non-zero pixels",
                    non_zero
                );
                return Ok(vec![]);
            }
        }

        // Direct index fallback for small unit test tables
        egraph.for_each_row(&func_name, |vals| {
            if vals.len() >= 2 {
                let idx = egraph.eval_i64(vals[0]);
                if idx >= 0 && (idx as usize) < framebuffer.len() {
                    framebuffer[idx as usize] = egraph.eval_i64(vals[1]) as u32;
                }
            }
        })?;
        let non_zero = framebuffer.iter().filter(|&&x| x != 0).count();
        println!("Draw command executed - {} non-zero pixels", non_zero);
        Ok(vec![])
    }
}
