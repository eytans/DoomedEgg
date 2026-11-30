use doomed_egg::{
    copy_framebuffer_from_data, framebuffer_to_rgba_bytes, load_degg_into_egraph, read_pc,
    read_word, DrawCommand, SyscallHost, DG_SCREENBUFFER_PTR_ADDR, SCREEN_HEIGHT, SCREEN_PIXELS,
    SCREEN_WIDTH,
};
use egglog::EGraph;
use image::{ImageBuffer, Rgba};
use std::env;
use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Instant;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();

    if args.len() < 2 {
        eprintln!(
            "Usage:\n  {} <egglog_file> [output_image.png]\n  {} --bench <doom.degg|doom.egg> <steps> [output_image.png]",
            args[0], args[0]
        );
        std::process::exit(1);
    }

    if args[1] == "--bench" || args[1] == "--play" {
        if args.len() < 4 {
            eprintln!(
                "Usage: {} --bench|--play <doom.degg|doom.egg> <steps> [output_image.png]",
                args[0]
            );
            std::process::exit(1);
        }
        let auto_play = args[1] == "--play";
        let input_file = &args[2];
        let steps: usize = args[3].parse()?;
        let output_image = args.get(4).map(String::as_str);
        return run_bench(input_file, steps, output_image, auto_play);
    }

    let egglog_file = &args[1];
    let output_image = args.get(2);

    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));

    let draw_cmd = DrawCommand::new(framebuffer.clone());
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;

    println!("Running egglog program...");
    let start = Instant::now();
    let outputs = egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;
    let elapsed = start.elapsed();

    for out in outputs {
        println!("{}", out);
    }

    println!("Ran egglog program successfully in {:?}", elapsed);

    let fb = framebuffer.lock().unwrap();
    let non_zero = fb.iter().filter(|&&x| x != 0).count();
    println!(
        "Framebuffer has {} non-zero pixels out of {}",
        non_zero, SCREEN_PIXELS
    );

    if let Some(output_path) = output_image {
        save_png(&fb, output_path)?;
    }

    Ok(())
}

fn run_bench(
    input_file: &str,
    steps: usize,
    output_image: Option<&str>,
    auto_play: bool,
) -> Result<(), Box<dyn std::error::Error>> {
    println!("Loading: {}", input_file);
    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));
    egraph.add_command(
        "draw".to_string(),
        Arc::new(DrawCommand::new(framebuffer.clone())),
    )?;

    let t_load = Instant::now();
    if input_file.ends_with(".degg") {
        let (ni, nd) = load_degg_into_egraph(&mut egraph, "riscv.egg", input_file)?;
        println!(
            "Loaded binary .degg ({} instrs, {} data words) in {:?}",
            ni,
            nd,
            t_load.elapsed()
        );
    } else {
        let program_text = fs::read_to_string(input_file)?;
        egraph.parse_and_run_program(Some(input_file.to_string()), &program_text)?;
        println!("Loaded .egg program in {:?}", t_load.elapsed());
    }

    // For DOOM images starting at 0x80000000, fast-forward past _start's 17M-step
    // BSS clear loop (0x80000028) since sparse `:default 0` RAM is already zeroed.
    if input_file.contains("doom") && read_pc(&egraph) == Some(0x80000000) {
        egraph.set_i64("reg", &[2], 0x84000000)?;
        egraph.set_i64("pc", &[], 0x80000028)?;
    }

    let wad_dirs = vec![PathBuf::from("."), PathBuf::from("doomgeneric")];
    let mut host = SyscallHost::new(framebuffer.clone(), wad_dirs);

    println!("Executing up to {} depth-first egglog steps...", steps);
    let t_exec = Instant::now();
    let (ran_steps, frames) = if !auto_play {
        host.run_steps_df(&mut egraph, steps)?
    } else {
        // Scripted interactive gameplay: press Enter across menu screens to start E1M1,
        // then walk forward and fire!
        let mut total_ran = 0usize;
        let mut total_frames = 0u64;
        let mut injected_stage = 0u64;
        while total_ran < steps && !host.exited {
            let chunk = (steps - total_ran).min(250_000);
            let (ran, f) = host.run_steps_df(&mut egraph, chunk)?;
            total_ran += ran;
            total_frames += f;
            if ran == 0 {
                break;
            }
            if host.frame_count > injected_stage {
                injected_stage = host.frame_count;
                match host.frame_count {
                    // Frame 1: open main menu, Frame 2: New Game, Frame 3: Episode 1, Frame 4: Hurt Me Plenty
                    1 | 2 | 3 | 4 => {
                        host.push_key(true, 13);  // Enter down
                        host.push_key(false, 13); // Enter up
                    }
                    // After melt wipe completes (~frame 24), walk forward (0xad) and fire (0xa3)!
                    25 => {
                        host.push_key(true, 0xad);
                        host.push_key(true, 0xa3);
                    }
                    28 => {
                        host.push_key(false, 0xa3);
                        host.push_key(false, 0xad);
                    }
                    _ => {}
                }
            }
        }
        (total_ran, total_frames)
    };
    let exec_elapsed = t_exec.elapsed();

    let steps_per_sec = ran_steps as f64 / exec_elapsed.as_secs_f64();
    println!(
        "Executed {} steps in {:?} ({:.1} steps/sec, {} frames drawn)",
        ran_steps, exec_elapsed, steps_per_sec, frames
    );
    if let Some(pc) = read_pc(&egraph) {
        println!("  pc = 0x{:08x} ({})", pc as u32, pc);
        if pc == 0 {
            for r in 1..32 {
                let v = doomed_egg::read_reg(&egraph, r);
                if v != 0 {
                    println!("    x{:02} = 0x{:08x} ({})", r, v, v as i32);
                }
            }
        }
    }
    let ptr = read_word(&egraph, DG_SCREENBUFFER_PTR_ADDR);
    println!("  DG_ScreenBuffer = 0x{:08x}", ptr);

    let t_draw = Instant::now();
    {
        let mut fb = framebuffer.lock().unwrap();
        let nz = copy_framebuffer_from_data(&egraph, &mut fb).unwrap_or(0);
        println!(
            "Framebuffer copy elapsed: {:?} ({} non-zero pixels)",
            t_draw.elapsed(),
            nz
        );
    }

    if let Some(output_path) = output_image {
        let fb = framebuffer.lock().unwrap();
        save_png(&fb, output_path)?;
    }

    Ok(())
}

fn save_png(fb: &[u32], output_path: &str) -> Result<(), Box<dyn std::error::Error>> {
    println!("Creating image...");
    let rgba = framebuffer_to_rgba_bytes(fb);
    let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
        ImageBuffer::from_raw(SCREEN_WIDTH as u32, SCREEN_HEIGHT as u32, rgba)
            .expect("framebuffer dimensions match RGBA buffer length");
    println!("Saving image to: {}", output_path);
    img.save(output_path)?;
    println!("Image saved successfully!");
    Ok(())
}
