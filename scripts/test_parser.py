#!/usr/bin/env python3
"""
Test script for the DOOM RISC-V ASM parser.
Tests parsing of the first 50 lines of doomgeneric_riscv.asm.
"""

import subprocess
import sys
import os


def run_parser(asm_file, output_file):
    """Run the parser and return the output."""
    result = subprocess.run(
        [sys.executable, "parse_doom_asm.py", asm_file, output_file],
        capture_output=True,
        text=True,
        cwd=os.path.dirname(__file__),
    )
    return result


def test_first_50_lines():
    """Test parsing of the first 50 lines."""
    # Create test input (first 50 lines)
    asm_content = """80000000:	04000117          	auipc	sp,0x4000
80000004:	00010113          	mv	sp,sp
80000008:	00067517          	auipc	a0,0x67
8000000c:	aac50513          	addi	a0,a0,-1364
80000010:	010a2597          	auipc	a1,0x10a2
80000014:	3d458593          	addi	a1,a1,980
80000018:	00b57863          	bgeu	a0,a1,80000028
8000001c:	00052023          	sw	zero,0(a0)
80000020:	00450513          	addi	a0,a0,4
80000024:	ff5ff06f          	j	80000018
80000028:	00000513          	li	a0,0
8000002c:	00000593          	li	a1,0
80000030:	0483c0ef          	jal	8003c078
80000034:	6703b0ef          	jal	8003b6a4
80000038:	0000006f          	j	80000038
8000003c:	00008067          	ret
80000040:	ff010113          	addi	sp,sp,-16
80000044:	00452703          	lw	a4,4(a0)
80000048:	00c52783          	lw	a5,12(a0)
8000004c:	00052683          	lw	a3,0(a0)
80000050:	00812423          	sw	s0,8(sp)
80000054:	00852403          	lw	s0,8(a0)
80000058:	00912223          	sw	s1,4(sp)
8000005c:	01212023          	sw	s2,0(sp)
80000060:	00112623          	sw	ra,12(sp)
80000064:	00058493          	mv	s1,a1
80000068:	40f70933          	sub	s2,a4,a5
8000006c:	40d40433          	sub	s0,s0,a3
80000070:	06f71663          	bne	a4,a5,800000dc
80000074:	800007b7          	lui	a5,0x80000
80000078:	02044a63          	bltz	s0,800000ac
8000007c:	fff78793          	addi	a5,a5,-1
80000080:	00f5a223          	sw	a5,4(a1)
80000084:	02041863          	bnez	s0,800000b4
80000088:	00c12083          	lw	ra,12(sp)
8000008c:	00812403          	lw	s0,8(sp)
80000090:	80000537          	lui	a0,0x80000
80000094:	fff50513          	addi	a0,a0,-1
80000098:	00a4a023          	sw	a0,0(s1)
8000009c:	00012903          	lw	s2,0(sp)
800000a0:	00412483          	lw	s1,4(sp)
800000a4:	01010113          	addi	sp,sp,16
"""

    test_input_file = "build/test_input.asm"
    test_output_file = "build/test_output.egg"

    # Write test input
    with open(test_input_file, "w") as f:
        f.write(asm_content)

    # Run parser
    result = run_parser(test_input_file, test_output_file)

    # Check that it ran successfully
    if result.returncode != 0:
        print(f"Parser failed: {result.stderr}")
        return False

    # Check that output file exists
    if not os.path.exists(test_output_file):
        print("Output file not created")
        return False

    # Read output
    with open(test_output_file, "r") as f:
        output = f.read()

    # Expected instructions (subset)
    expected_lines = [
        "(set (imem 0) (AUIPC 2 16384))",
        "(set (imem 4) (ADDI 2 2 0))",
        "(set (imem 8) (AUIPC 10 103))",
        "(set (imem 12) (ADDI 10 10 -1364))",
        "(set (imem 16) (AUIPC 11 4258))",
        "(set (imem 20) (ADDI 11 11 980))",
        "(set (imem 24) (BGEU 10 11 16))",
        "(set (imem 28) (SW 0 10 0))",
        "(set (imem 32) (ADDI 10 10 4))",
        "(set (imem 36) (JAL 0 -12))",
        "(set (imem 40) (ADDI 10 0 0))",
        "(set (imem 44) (ADDI 11 0 0))",
    ]

    for expected in expected_lines:
        if expected not in output:
            print(f"Expected instruction not found: {expected}")
            return False

    print(f"Successfully parsed {len(expected_lines)} expected instructions")
    print(f"Parser output: {result.stderr.strip()}")

    return True


if __name__ == "__main__":
    if test_first_50_lines():
        print("All tests passed!")
        sys.exit(0)
    else:
        print("Tests failed!")
        sys.exit(1)
