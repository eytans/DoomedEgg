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

fn pack_ext(tag: i64, fa: i64, fb: i64, fc: i64, fd: i64, imm1: i64, imm2: i64) -> i64 {
    (imm2 << 37)
        | ((imm1 & 4095) << 25)
        | ((fd & 31) << 20)
        | ((fc & 31) << 15)
        | ((fb & 31) << 10)
        | ((fa & 31) << 5)
        | (tag & 31)
}

fn pack_muldiv(sub: i64, rd: i64, rs1: i64, rs2: i64) -> i64 {
    ((rs2 & 31) << 18) | ((rs1 & 31) << 13) | ((rd & 31) << 8) | ((sub & 7) << 5) | 10
}

#[test]
fn test_rv32m_muldiv_spec() {
    let mut egraph = EGraph::default();
    let prog = format!(
        r#"
(include "riscv.egg")
(set (pc) 0)
;; x1 = 0x80000000 (-2147483648 / 2147483648u)
;; x2 = 0xFFFFFFFF (-1 / 4294967295u)
;; x3 = 0x00000000 (0)
;; x4 = 7
;; x5 = 0xFFFFFFF9 (-7)
;; x6 = 2
;; x7 = 0x12345678
;; x8 = 0x9ABCDEF0
(set (reg 1) 2147483648)
(set (reg 2) 4294967295)
(set (reg 3) 0)
(set (reg 4) 7)
(set (reg 5) 4294967289)
(set (reg 6) 2)
(set (reg 7) 305419896)
(set (reg 8) 2596069104)

;; 0: MUL x10, x2, x2 -> (-1)*(-1) = 1
(set (imem 0) {})
;; 4: MUL x11, x1, x1 -> (0x80000000*0x80000000) low32 = 0
(set (imem 4) {})
;; 8: MULH x12, x1, x1 -> (-2^31)*(-2^31) >> 32 = +2^30 = 0x40000000
(set (imem 8) {})
;; 12: MULH x13, x2, x4 -> (-1)*7 >> 32 = -1 (0xFFFFFFFF)
(set (imem 12) {})
;; 16: MULHSU x14, x2, x2 -> (-1)*0xFFFFFFFF >> 32 = -1 (0xFFFFFFFF)
(set (imem 16) {})
;; 20: MULHSU x15, x1, x2 -> (-2^31)*(2^32-1) >> 32 = -2^31 = 0x80000000
(set (imem 20) {})
;; 24: MULHU x16, x2, x2 -> (0xFFFFFFFF*0xFFFFFFFF) >> 32 = 0xFFFFFFFE
(set (imem 24) {})
;; 28: MULHU x17, x7, x8 -> (0x12345678*0x9ABCDEF0) >> 32 = 0x0B00EA4E (184609358)
(set (imem 28) {})
;; 32: DIV x18, x1, x2 -> INT_MIN / -1 = INT_MIN (0x80000000)
(set (imem 32) {})
;; 36: DIV x19, x4, x3 -> 7 / 0 = -1 (0xFFFFFFFF)
(set (imem 36) {})
;; 40: DIV x20, x5, x6 -> -7 / 2 = -3 (0xFFFFFFFD)
(set (imem 40) {})
;; 44: DIVU x21, x2, x6 -> 0xFFFFFFFF / 2 = 0x7FFFFFFF
(set (imem 44) {})
;; 48: DIVU x22, x4, x3 -> 7 / 0 = 0xFFFFFFFF
(set (imem 48) {})
;; 52: REM x23, x1, x2 -> INT_MIN % -1 = 0
(set (imem 52) {})
;; 56: REM x24, x4, x3 -> 7 % 0 = 7
(set (imem 56) {})
;; 60: REM x25, x5, x6 -> -7 % 2 = -1 (0xFFFFFFFF)
(set (imem 60) {})
;; 64: REMU x26, x2, x6 -> 0xFFFFFFFF % 2 = 1
(set (imem 64) {})
;; 68: REMU x27, x5, x3 -> x5 % 0 = x5 (4294967289)
(set (imem 68) {})
;; 72: MUL x0, x7, x8 -> x0 stays 0!
(set (imem 72) {})

(run 30)
(check (= (pc) 76))
(check (= (reg 0) 0))
(check (= (reg 10) 1))
(check (= (reg 11) 0))
(check (= (reg 12) 1073741824))
(check (= (reg 13) 4294967295))
(check (= (reg 14) 4294967295))
(check (= (reg 15) 2147483648))
(check (= (reg 16) 4294967294))
(check (= (reg 17) 184609358))
(check (= (reg 18) 2147483648))
(check (= (reg 19) 4294967295))
(check (= (reg 20) 4294967293))
(check (= (reg 21) 2147483647))
(check (= (reg 22) 4294967295))
(check (= (reg 23) 0))
(check (= (reg 24) 7))
(check (= (reg 25) 4294967295))
(check (= (reg 26) 1))
(check (= (reg 27) 4294967289))
"#,
        pack_muldiv(0, 10, 2, 2),
        pack_muldiv(0, 11, 1, 1),
        pack_muldiv(1, 12, 1, 1),
        pack_muldiv(1, 13, 2, 4),
        pack_muldiv(2, 14, 2, 2),
        pack_muldiv(2, 15, 1, 2),
        pack_muldiv(3, 16, 2, 2),
        pack_muldiv(3, 17, 7, 8),
        pack_muldiv(4, 18, 1, 2),
        pack_muldiv(4, 19, 4, 3),
        pack_muldiv(4, 20, 5, 6),
        pack_muldiv(5, 21, 2, 6),
        pack_muldiv(5, 22, 4, 3),
        pack_muldiv(6, 23, 1, 2),
        pack_muldiv(6, 24, 4, 3),
        pack_muldiv(6, 25, 5, 6),
        pack_muldiv(7, 26, 2, 6),
        pack_muldiv(7, 27, 5, 3),
        pack_muldiv(0, 0, 7, 8),
    );
    egraph
        .parse_and_run_program(Some("rv32m_test.egg".to_string()), &prog)
        .unwrap();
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
        pack_ext(16, 1, 0, 1, 1, 100, -4),
        pack_ext(16, 0, 1, 2, 0, 5, -1),
        pack_ext(20, 3, 0, 3, 3, 2040, 16),
        pack_ext(18, 3, 1, 3, 2, 20, 20),
        pack_ext(17, 4, 3, 4, 4, 0, 4),
        pack_ext(19, 5, 3, 6, 5, 16, -16),
        pack_ext(21, 3, 6, 7, 6, 24, 20),
        (8i64 << 17) | 6, // JAL x0, +8 (56 + 8 = 64)
        pack_ext(16, 8, 0, 9, 0, 999, 77),
        (77i64 << 15) | (9i64 << 5) | 0, // ADDI x9, x0, 77
    );
    egraph
        .parse_and_run_program(Some("ext_macro_test.egg".to_string()), &prog)
        .unwrap();
}

#[test]
fn test_multi_op_fusions_and_hazards() {
    let mut egraph = EGraph::default();
    let pack_lbu3 = |base: i64, r1: i64, r2: i64, r3: i64, o1: i64, o2: i64, o3: i64| -> i64 {
        ((o3 & 255) << 41)
            | ((o2 & 255) << 33)
            | ((o1 & 255) << 25)
            | ((r3 & 31) << 20)
            | ((r2 & 31) << 15)
            | ((r1 & 31) << 10)
            | ((base & 31) << 5)
            | 22
    };
    let pack_sll_or = |rd1: i64, rs1: i64, rs2: i64, rd2: i64, other: i64| -> i64 {
        ((other & 31) << 25)
            | ((rd2 & 31) << 20)
            | ((rs2 & 31) << 15)
            | ((rs1 & 31) << 10)
            | ((rd1 & 31) << 5)
            | 23
    };
    let pack_3x12 = |tag: i64, a: i64, b: i64, c: i64, d: i64, i0: i64, i1: i64, i2: i64| -> i64 {
        ((i2 & 4095) << 49)
            | ((i1 & 4095) << 37)
            | ((i0 & 4095) << 25)
            | ((d & 31) << 20)
            | ((c & 31) << 15)
            | ((b & 31) << 10)
            | ((a & 31) << 5)
            | tag
    };
    let pack_add_lbu = |rd1: i64, rs1: i64, rs2: i64, rd2: i64, off: i64| -> i64 {
        (off << 25) | ((rd2 & 31) << 20) | ((rs2 & 31) << 15) | ((rs1 & 31) << 10) | ((rd1 & 31) << 5) | 27
    };
    let pack_addi_add_bne = |cnt: i64, dst: i64, stride: i64, lim: i64, imm8: i64, off: i64| -> i64 {
        (off << 33) | ((imm8 & 255) << 25) | ((lim & 31) << 20) | ((stride & 31) << 15) | ((dst & 31) << 10) | ((cnt & 31) << 5) | 28
    };
    let pack_addi_sb_bne = |ptr: i64, val: i64, r1: i64, r2: i64, imm1: i64, off_sb: i64, off_br: i64| -> i64 {
        (off_br << 49) | ((off_sb & 4095) << 37) | ((imm1 & 4095) << 25) | ((r2 & 31) << 20) | ((r1 & 31) << 15) | ((val & 31) << 10) | ((ptr & 31) << 5) | 29
    };
    let pack_lbu_lw = |r1: i64, b1: i64, r2: i64, b2: i64, o1: i64, o2: i64| -> i64 {
        ((o2 & 4095) << 37) | ((o1 & 4095) << 25) | ((b2 & 31) << 20) | ((r2 & 31) << 15) | ((b1 & 31) << 10) | ((r1 & 31) << 5) | 30
    };
    let pack_beq_bne = |a1: i64, b1: i64, a2: i64, b2: i64, o1: i64, o2: i64| -> i64 {
        ((o2 & 16383) << 39) | ((o1 & 16383) << 25) | ((b2 & 31) << 20) | ((a2 & 31) << 15) | ((b1 & 31) << 10) | ((a1 & 31) << 5) | 31
    };

    let prog = format!(
        r#"
(include "riscv.egg")
(set (pc) 0)
;; Memory setup at 4096..4112:
;;   4096 = 0x11223344 (bytes: 0x44, 0x33, 0x22, 0x11)
;;   4100 = 0x55667788 (bytes: 0x88, 0x77, 0x66, 0x55)
;;   4104 = 0xAABBCCDD
(set (data 4096) 287454020)
(set (data 4100) 1432778632)
(set (data 4104) 2864434397)
(set (reg 1) 4096)
(set (reg 2) 8)
(set (reg 3) 4)
(set (reg 20) 4112)
(set (reg 21) 0)
(set (reg 22) 2)

;; 0: LBU3 same-word with r3==base (x10=0x44, x11=0x33, x1=0x22 from 0,1,2(x1)) -> pc=12
(set (imem 0) {})
;; 12: LBU3 cross-word (restore x1=4096 first via data[4096]?; instead use x23=4096):
;;     Let's pre-set x23=4096 and read offsets 2, 3, 4(x23) -> 0x22, 0x11, 0x88!
(set (reg 23) 4096)
(set (imem 12) {})
;; 24: SLL-OR: sll x15, x10(0x44), x2(8) [=0x4400]; or x11(0x33), x11, x15 [=0x4433] -> pc=32
(set (imem 24) {})
;; 32: SW3: sw x10, 0(x20); sw x11, 4(x20); sw x12, 8(x20) -> pc=44
(set (imem 32) {})
;; 44: LW3 with r3==base: lw x16, 0(x20); lw x17, 4(x20); lw x20, 8(x20) -> pc=56
(set (imem 44) {})
;; 56: SW-ADDI-ADDI: sw x16, 0(x23); addi x21, x21, 1; addi x23, x23, 4 -> pc=68
;;     Wait: use x24=4200 so we don't overwrite 4096!
(set (reg 24) 4200)
(set (imem 56) {})
;; 68: ADD-LBU with rd1==rd2: add x25, x23(4096), x3(4) [=4100]; lbu x25, 1(x25) [=0x77] -> pc=76
(set (imem 68) {})
;; 76: LBU-LW with RAW hazard (r1=x26=0x88 from 4(x23), then lw x27, 4096-0x88 -> use non-RAW: r1=x26=0x88, r2=x27=data[4104])
(set (imem 76) {})
;; 84: ADDI-ADD-BNE (not taken: x21 goes 1->2 == x22(2), x28 += x3(4) -> pc=96)
(set (reg 28) 10)
(set (imem 84) {})
;; 96: ADDI-SB-BNE (x29=4204 -> +1 = 4205, sb x10(0x44) at -1(4205)=4204, bne x29, x30(4205) not taken -> pc=108)
(set (reg 29) 4204)
(set (reg 30) 4205)
(set (imem 96) {})
;; 108: BEQ-BNE: beq x21(2), x22(2), +12 -> taken to 120!
(set (imem 108) {})
;; 120: BEQ-BNE: beq x21(2), x3(4), +40 [not taken]; bne x21(2), x3(4), +12 [taken -> 120+4+12=136]
(set (imem 120) {})

(run 30)
(check (= (pc) 136))
(check (= (reg 10) 68))
(check (= (reg 1) 34))
(check (= (reg 12) 34))
(check (= (reg 13) 17))
(check (= (reg 14) 136))
(check (= (reg 15) 17408))
(check (= (reg 11) 17459))
(check (= (reg 16) 68))
(check (= (reg 17) 17459))
(check (= (reg 20) 34))
(check (= (data 4200) 68))
(check (= (reg 21) 2))
(check (= (reg 24) 4204))
(check (= (reg 25) 119))
(check (= (reg 26) 136))
(check (= (reg 27) 2864434397))
(check (= (reg 28) 14))
(check (= (reg 29) 4205))
(check (= (data 4204) 68))
"#,
        pack_lbu3(1, 10, 11, 1, 0, 1, 2),
        pack_lbu3(23, 12, 13, 14, 2, 3, 4),
        pack_sll_or(15, 10, 2, 11, 11),
        pack_3x12(26, 20, 10, 11, 12, 0, 4, 8),
        pack_3x12(25, 20, 16, 17, 20, 0, 4, 8),
        pack_3x12(24, 24, 16, 21, 24, 0, 1, 4),
        pack_add_lbu(25, 23, 3, 25, 1),
        pack_lbu_lw(26, 23, 27, 23, 4, 8),
        pack_addi_add_bne(21, 28, 3, 22, 1, -20),
        pack_addi_sb_bne(29, 10, 29, 30, 1, -1, -20),
        pack_beq_bne(21, 22, 21, 3, 12, 40),
        pack_beq_bne(21, 3, 21, 3, 40, 12),
    );
    egraph
        .parse_and_run_program(Some("multi_op_test.egg".to_string()), &prog)
        .unwrap();
}
