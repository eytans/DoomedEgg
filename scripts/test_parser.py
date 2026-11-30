#!/usr/bin/env python3
"""
Test script for the RV32I ASM parser (parse_doom_asm.py).
Tests both unfused and fused 12-rule packed encodings.
"""

import os
import subprocess
import sys
import tempfile


import parse_doom_asm as p


def run_parser(asm_file, output_file, extra_args=()):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    return subprocess.run(
        [sys.executable, os.path.join(script_dir, "parse_doom_asm.py"), asm_file, output_file, *extra_args],
        capture_output=True,
        text=True,
    )


def test_first_lines():
    asm_content = """80000000:\t04000117          \tauipc\tsp,0x4000
80000004:\t00010113          \tmv\tsp,sp
80000008:\t00067517          \tauipc\ta0,0x67
8000000c:\taac50513          \taddi\ta0,a0,-1364
80000010:\t010a2597          \tauipc\ta1,0x10a2
80000014:\t3d458593          \taddi\ta1,a1,980
80000018:\t00b57863          \tbgeu\ta0,a1,80000028
8000001c:\t00052023          \tsw\tzero,0(a0)
80000020:\t00450513          \taddi\ta0,a0,4
80000024:\tfe051ce3          \tbne\ta0,a1,8000001c
80000028:\t00000513          \tli\ta0,0
"""
    with tempfile.TemporaryDirectory() as tmpdir:
        asm_path = os.path.join(tmpdir, "test.asm")
        out_unfused = os.path.join(tmpdir, "out_unfused.egg")
        out_fused = os.path.join(tmpdir, "out_fused.egg")
        with open(asm_path, "w") as f:
            f.write(asm_content)

        # 1. Unfused
        res = run_parser(asm_path, out_unfused, ["--no-fusion"])
        assert res.returncode == 0, f"Unfused parser failed: {res.stderr}"
        with open(out_unfused) as f:
            unfused = f.read()

        expected_unfused = [
            f"(set (imem {0x80000000}) {p.DecodedInstr(0x80000000, 'AUIPC', rd=2, imm=0x4000).packed()})",
            f"(set (imem {0x80000004}) {p.DecodedInstr(0x80000004, 'ADDI', rd=2, rs1=2, imm=0).packed()})",
            f"(set (imem {0x80000018}) {p.DecodedInstr(0x80000018, 'BGEU', rs1=10, rs2=11, imm=16).packed()})",
            f"(set (imem {0x8000001c}) {p.DecodedInstr(0x8000001c, 'SW', rs1=10, rs2=0, imm=0).packed()})",
        ]
        for line in expected_unfused:
            assert line in unfused, f"Missing unfused line: {line}"

        # 2. Fused (AUIPC+ADDI -> LI32, ADDI+BNE -> ADDI-BNE, keeping addr+4 unfused!)
        res = run_parser(asm_path, out_fused)
        assert res.returncode == 0, f"Fused parser failed: {res.stderr}"
        with open(out_fused) as f:
            fused = f.read()

        expected_a0 = (0x80000008 + (0x67 << 12) - 1364) & 0xFFFFFFFF
        expected_fused = [
            f"(set (imem {0x80000008}) {p.pack_li32(10, expected_a0, p.TAG_LI32)})",
            f"(set (imem {0x8000000c}) {p.DecodedInstr(0x8000000c, 'ADDI', rd=10, rs1=10, imm=-1364).packed()})",
            f"(set (imem {0x80000020}) {p.pack_addi_bne(10, 11, 4, -8)})",
            f"(set (imem {0x80000024}) {p.DecodedInstr(0x80000024, 'BNE', rs1=10, rs2=11, imm=-8).packed()})",
        ]
        for line in expected_fused:
            assert line in fused, f"Missing fused line: {line}"

    print("All parser tests passed!")


def test_ext_pair_fusions():
    asm_content = """80000100:\t00100093          \taddi\tra,zero,1
80000104:\tfff08113          \taddi\tsp,ra,-1
80000108:\t00012183          \tlw\tgp,0(sp)
8000010c:\t0041a203          \tlw\ttp,4(gp)
80000110:\t00312023          \tsw\tgp,0(sp)
80000114:\t00412223          \tsw\ttp,4(sp)
80000118:\t00812283          \tlw\tt0,8(sp)
8000011c:\t00128293          \taddi\tt0,t0,1
80000120:\t01010113          \taddi\tsp,sp,16
80000124:\t00512023          \tsw\tt0,0(sp)
80000128:\t00512223          \tsw\tt0,4(sp)
8000012c:\t00428293          \taddi\tt0,t0,4
"""
    with tempfile.TemporaryDirectory() as tmpdir:
        asm_path = os.path.join(tmpdir, "pairs.asm")
        out_path = os.path.join(tmpdir, "pairs.egg")
        with open(asm_path, "w") as f:
            f.write(asm_content)
        res = run_parser(asm_path, out_path)
        assert res.returncode == 0, f"Pair fusion parser failed: {res.stderr}"
        with open(out_path) as f:
            out = f.read()

        expected = [
            f"(set (imem {0x80000100}) {p.pack_ext_pair(p.EXT_ADDI_ADDI, 1, 0, 2, 1, 1, -1)})",
            f"(set (imem {0x80000104}) {p.DecodedInstr(0x80000104, 'ADDI', rd=2, rs1=1, imm=-1).packed()})",
            f"(set (imem {0x80000108}) {p.pack_ext_pair(p.EXT_LW_LW, 3, 2, 4, 3, 0, 4)})",
            f"(set (imem {0x80000110}) {p.pack_ext_pair(p.EXT_SW_SW, 2, 3, 2, 4, 0, 4)})",
            f"(set (imem {0x80000118}) {p.pack_ext_pair(p.EXT_LW_ADDI, 5, 2, 5, 5, 8, 1)})",
            f"(set (imem {0x80000120}) {p.pack_ext_pair(p.EXT_ADDI_SW, 2, 2, 2, 5, 16, 0)})",
            f"(set (imem {0x80000128}) {p.pack_ext_pair(p.EXT_SW_ADDI, 2, 5, 5, 5, 4, 4)})",
        ]
        for line in expected:
            assert line in out, f"Missing expected pair line: {line}"
    print("All ext pair fusion tests passed!")


if __name__ == "__main__":
    test_first_lines()
    test_ext_pair_fusions()
