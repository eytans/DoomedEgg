use doomed_egg::{
    framebuffer_to_rgba_bytes, DrawCommand, SyscallHost, DG_SCREENBUFFER_PTR_ADDR, SCREEN_PIXELS,
};
use egglog::EGraph;
use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

#[test]
fn test_draw_command_reads_sparse_data_framebuffer() {
    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));
    egraph
        .add_command(
            "draw".to_string(),
            Arc::new(DrawCommand::new(framebuffer.clone())),
        )
        .unwrap();

    let fb_addr: i64 = 0x82000000;
    let prog = format!(
        r#"
(include "riscv.egg")
(set (data {DG_SCREENBUFFER_PTR_ADDR}) {fb_addr})
(set (data {fb_addr}) 16711680)
(set (data {}) 65280)
(set (data {}) 255)
(draw "data")
"#,
        fb_addr + 4,
        fb_addr + 8
    );

    egraph
        .parse_and_run_program(Some("sparse_draw_test.egg".to_string()), &prog)
        .unwrap();

    let fb = framebuffer.lock().unwrap();
    assert_eq!(fb[0], 0x00FF0000);
    assert_eq!(fb[1], 0x0000FF00);
    assert_eq!(fb[2], 0x000000FF);
    assert_eq!(fb[3], 0);

    let rgba = framebuffer_to_rgba_bytes(&fb);
    assert_eq!(&rgba[0..4], &[255, 0, 0, 255]);
    assert_eq!(&rgba[4..8], &[0, 255, 0, 255]);
    assert_eq!(&rgba[8..12], &[0, 0, 255, 255]);
}

#[test]
fn test_riscv_unit_suite() {
    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));
    egraph
        .add_command("draw".to_string(), Arc::new(DrawCommand::new(framebuffer)))
        .unwrap();

    let program_text = fs::read_to_string("riscv_test.egg").unwrap();
    egraph
        .parse_and_run_program(Some("riscv_test.egg".to_string()), &program_text)
        .unwrap();
}

#[test]
fn test_visual_smoke_rv32i_plasma_draws_frame() {
    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));
    egraph
        .add_command(
            "draw".to_string(),
            Arc::new(DrawCommand::new(framebuffer.clone())),
        )
        .unwrap();

    let program_text = fs::read_to_string("visual_smoke_test.egg").unwrap();
    egraph
        .parse_and_run_program(Some("visual_smoke_test.egg".to_string()), &program_text)
        .unwrap();

    let mut host = SyscallHost::new(framebuffer.clone(), vec![PathBuf::from(".")]);
    host.echo_stdout = false;
    let (steps, frames) = host.run_steps_df(&mut egraph, 200_000).unwrap();
    assert!(steps > 1000, "expected RV32I smoke test to run >1000 steps");
    assert_eq!(frames, 1, "expected RV32I smoke test to trigger DG_DrawFrame");

    let fb = framebuffer.lock().unwrap();
    let non_zero = fb.iter().filter(|&&x| x != 0).count();
    assert_eq!(non_zero, 4096, "expected 64x64 color gradient pixels drawn");
}

fn pack_ext(sub: i64, fa: i64, fb: i64, fc: i64, fd: i64, imm1: i64, imm2: i64) -> i64 {
    (imm2 << 39)
        | ((imm1 & 4095) << 27)
        | ((fd & 31) << 22)
        | ((fc & 31) << 17)
        | ((fb & 31) << 12)
        | ((fa & 31) << 7)
        | ((sub & 7) << 4)
        | 15
}

#[test]
fn test_ext_macro_pair_fusions_and_hazards() {
    let mut egraph = EGraph::default();
    let prog = format!(
        r#"
(include "riscv.egg")
(set (pc) 0)
;; Seed memory for LW+LW pointer chase: data[2040] = 2044, data[2048] = 0xCAFEBABE
(set (data 2040) 2044)
(set (data 2048) 3405691582)

;; 0: ADDI+ADDI with RAW hazard + WAW same rd (x1 = 0 + 100; x1 = x1 - 4 = 96)
(set (imem 0) {})
;; 8: ADDI+ADDI with x0 first + negative imm2 (x0 = x1 + 5 [ignored]; x2 = x0 - 1 = 0xFFFFFFFF)
(set (imem 8) {})
;; 16: ADDI+SW with RAW on BOTH base and value (x3 = 0 + 2040; sw x3, 16(x3) -> data[2056] = 2040)
(set (imem 16) {})
;; 24: SW+SW to SAME address (sw x1, 20(x3); sw x2, 20(x3) -> second write 0xFFFFFFFF wins!)
(set (imem 24) {})
;; 32: LW+LW pointer chase with RAW + WAW (lw x4, 0(x3) [=2044]; lw x4, 4(x4) [=data[2048]=0xCAFEBABE])
(set (imem 32) {})
;; 40: LW+ADDI with RAW (lw x5, 16(x3) [=2040]; addi x6, x5, -16 [=2024])
(set (imem 40) {})
;; 48: SW+ADDI (sw x6, 24(x3) [=2024]; addi x7, x6, 20 [=2044])
(set (imem 48) {})
;; 56: JAL x0, +8 -> jump directly to addr+4 (64 = second half of an ADDI+ADDI at 60!)
(set (imem 56) {})
;; 60: ADDI+ADDI (x8 = 999; x9 = 77) — skipped by jump to 64!
(set (imem 60) {})
;; 64: unfused ADDI x9, x0, 77
(set (imem 64) {})

(run 20)
(check (= (pc) 68))
(check (= (reg 0) 0))
(check (= (reg 1) 96))
(check (= (reg 2) 4294967295))
(check (= (reg 3) 2040))
(check (= (data 2056) 2040))
(check (= (data 2060) 4294967295))
(check (= (reg 4) 3405691582))
(check (= (reg 5) 2040))
(check (= (reg 6) 2024))
(check (= (data 2064) 2024))
(check (= (reg 7) 2044))
(check (= (reg 9) 77))
(fail (check (= (reg 8) 999)))
"#,
        pack_ext(0, 1, 0, 1, 1, 100, -4),
        pack_ext(0, 0, 1, 2, 0, 5, -1),
        pack_ext(4, 3, 0, 3, 3, 2040, 16),
        pack_ext(2, 3, 1, 3, 2, 20, 20),
        pack_ext(1, 4, 3, 4, 4, 0, 4),
        pack_ext(3, 5, 3, 6, 5, 16, -16),
        pack_ext(5, 3, 6, 7, 6, 24, 20),
        (8i64 << 16) | 6, // JAL x0, +8 (56 + 8 = 64)
        pack_ext(0, 8, 0, 9, 0, 999, 77),
        (77i64 << 14) | (9i64 << 4) | 0, // ADDI x9, x0, 77
    );
    egraph
        .parse_and_run_program(Some("ext_macro_test.egg".to_string()), &prog)
        .unwrap();
}
