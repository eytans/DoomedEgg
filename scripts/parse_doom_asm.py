#!/usr/bin/env python3
"""
Script to parse RISC-V assembly (.asm) file and convert to .egg format instructions.
"""

import re
import sys
from typing import Dict, List, Tuple, Optional

# RISC-V register mapping
REGISTERS = {
    "zero": 0,
    "x0": 0,
    "ra": 1,
    "x1": 1,
    "sp": 2,
    "x2": 2,
    "gp": 3,
    "x3": 3,
    "tp": 4,
    "x4": 4,
    "t0": 5,
    "x5": 5,
    "t1": 6,
    "x6": 6,
    "t2": 7,
    "x7": 7,
    "s0": 8,
    "fp": 8,
    "x8": 8,
    "s1": 9,
    "x9": 9,
    "a0": 10,
    "x10": 10,
    "a1": 11,
    "x11": 11,
    "a2": 12,
    "x12": 12,
    "a3": 13,
    "x13": 13,
    "a4": 14,
    "x14": 14,
    "a5": 15,
    "x15": 15,
    "a6": 16,
    "x16": 16,
    "a7": 17,
    "x17": 17,
    "s2": 18,
    "x18": 18,
    "s3": 19,
    "x19": 19,
    "s4": 20,
    "x20": 20,
    "s5": 21,
    "x21": 21,
    "s6": 22,
    "x22": 22,
    "s7": 23,
    "x23": 23,
    "s8": 24,
    "x24": 24,
    "s9": 25,
    "x25": 25,
    "s10": 26,
    "x26": 26,
    "s11": 27,
    "x27": 27,
    "t3": 28,
    "x28": 28,
    "t4": 29,
    "x29": 29,
    "t5": 30,
    "x30": 30,
    "t6": 31,
    "x31": 31,
}


def parse_immediate(imm_str: str) -> int:
    """Parse immediate value, handling hex and decimal, with optional trailing text."""
    # Take only the first part before any space or other separator
    imm_str = imm_str.split()[0].split("<")[0].strip()

    # Check if it looks like hex (contains a-f or A-F, or is a long number)
    looks_like_hex = any(c in "abcdefABCDEF" for c in imm_str) or (
        len(imm_str) > 6 and imm_str.replace("-", "").isdigit()
    )

    if looks_like_hex:
        # Try hex first
        try:
            return int(imm_str, 16)
        except ValueError:
            pass

    # Try decimal
    try:
        return int(imm_str)
    except ValueError:
        # Try hex as fallback
        try:
            return int(imm_str, 16)
        except ValueError:
            raise ValueError(f"Cannot parse immediate: {imm_str}")


def parse_register(reg_str: str) -> int:
    """Parse register name to number."""
    if reg_str in REGISTERS:
        return REGISTERS[reg_str]
    raise ValueError(f"Unknown register: {reg_str}")


def parse_instruction(line: str) -> Optional[Tuple[int, str]]:
    """
    Parse a single assembly instruction line.
    Returns (address, egg_instruction) or None if not an instruction.
    """
    # Match pattern: address: hex_bytes instruction operands
    pattern = r"^([0-9a-f]+):\s+([0-9a-f]+)\s+(.+)$"
    match = re.match(pattern, line.strip())
    if not match:
        return None

    addr_hex, hex_bytes, instr_part = match.groups()
    address = int(addr_hex, 16) - 0x80000000  # Convert to 0-based address

    # Split instruction and operands - operands may contain commas
    parts = instr_part.split(None, 1)  # Split only on first space
    if not parts:
        return None

    mnemonic = parts[0].upper()
    if len(parts) > 1:
        operands_str = parts[1]
        # Remove comments (anything after #)
        operands_str = operands_str.split("#")[0].strip()
        # Split operands by comma, but handle parentheses
        operands = []
        current = ""
        paren_depth = 0
        for char in operands_str:
            if char == "(":
                paren_depth += 1
                current += char
            elif char == ")":
                paren_depth -= 1
                current += char
            elif char == "," and paren_depth == 0:
                operands.append(current.strip())
                current = ""
            else:
                current += char
        if current.strip():
            operands.append(current.strip())
    else:
        operands = []

    try:
        if mnemonic == "ADDI":
            # ADDI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"ADDI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])

            egg = f"(set (imem {address}) (ADDI {rd} {rs1} {imm}))"

        elif mnemonic == "AUIPC":
            # AUIPC rd, imm
            if len(operands) != 2:
                raise ValueError(f"AUIPC expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            imm = parse_immediate(operands[1])
            egg = f"(set (imem {address}) (AUIPC {rd} {imm}))"

        elif mnemonic == "BGEU":
            # BGEU rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BGEU expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - (address + 0x80000000)  # Relative offset
            egg = f"(set (imem {address}) (BGEU {rs1} {rs2} {offset}))"

        elif mnemonic == "SW":
            # SW rs2, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"SW expects 2 operands, got {len(operands)}")
            rs2 = parse_register(operands[0])
            offset_rs1 = operands[1]
            # Parse offset(rs1)
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (imem {address}) (SW {rs2} {rs1} {offset}))"
            else:
                raise ValueError(f"Invalid SW operands: {operands}")

        elif mnemonic == "LW":
            # LW rd, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"LW expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (imem {address}) (LW {rd} {rs1} {offset}))"
            else:
                raise ValueError(f"Invalid LW operands: {operands}")

        elif mnemonic == "JAL":
            # JAL rd, offset  or JAL offset (pseudo)
            if len(operands) == 1:
                # Pseudo: JAL offset -> JAL x0, offset
                target_addr = parse_immediate(operands[0])
                offset = target_addr - (address + 0x80000000)  # Relative offset
                egg = f"(set (imem {address}) (JAL 0 {offset}))"
            elif len(operands) == 2:
                rd = parse_register(operands[0])
                target_addr = parse_immediate(operands[1])
                offset = target_addr - (address + 0x80000000)  # Relative offset
                egg = f"(set (imem {address}) (JAL {rd} {offset}))"
            else:
                raise ValueError(f"JAL expects 1 or 2 operands, got {len(operands)}")

        elif mnemonic == "J":
            # J offset (pseudo for JAL x0, offset)
            if len(operands) != 1:
                raise ValueError(f"J expects 1 operand, got {len(operands)}")
            target_addr = parse_immediate(operands[0])
            offset = target_addr - (address + 0x80000000)  # Relative offset
            egg = f"(set (imem {address}) (JAL 0 {offset}))"

        elif mnemonic == "LI":
            # LI rd, imm (pseudo for ADDI rd, x0, imm)
            if len(operands) != 2:
                raise ValueError(f"LI expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            imm = parse_immediate(operands[1])
            egg = f"(set (imem {address}) (ADDI {rd} 0 {imm}))"

        elif mnemonic == "MV":
            # MV rd, rs1 (pseudo for ADDI rd, rs1, 0)
            if len(operands) != 2:
                raise ValueError(f"MV expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (imem {address}) (ADDI {rd} {rs1} 0))"

        elif mnemonic == "RET":
            # RET (pseudo for JALR x0, x1, 0)
            if len(operands) != 0:
                raise ValueError(f"RET expects 0 operands, got {len(operands)}")
            egg = f"(set (imem {address}) (JALR 0 1 0))"

        else:
            # Unknown instruction, skip
            return None

        return (address, egg)

    except (ValueError, IndexError) as e:
        print(f"Error parsing line '{line}': {e}", file=sys.stderr)
        return None

    addr_hex, hex_bytes, instr_part = match.groups()
    address = int(addr_hex, 16)

    # Split instruction and operands
    parts = instr_part.split()
    if not parts:
        return None

    mnemonic = parts[0].upper()
    operands = parts[1:]

    try:
        if mnemonic == "ADDI":
            # ADDI rd, rs1, imm
            rd = parse_register(operands[0].rstrip(","))
            rs1 = parse_register(operands[1].rstrip(","))
            imm = parse_immediate(operands[2])
            egg = f"(set (imem {address}) (ADDI {rd} {rs1} {imm}))"

        elif mnemonic == "AUIPC":
            # AUIPC rd, imm
            rd = parse_register(operands[0].rstrip(","))
            imm = parse_immediate(operands[1])
            egg = f"(set (imem {address}) (AUIPC {rd} {imm}))"

        elif mnemonic == "BGEU":
            # BGEU rs1, rs2, offset
            rs1 = parse_register(operands[0].rstrip(","))
            rs2 = parse_register(operands[1].rstrip(","))
            offset = parse_immediate(operands[2])
            egg = f"(set (imem {address}) (BGEU {rs1} {rs2} {offset}))"

        elif mnemonic == "SW":
            # SW rs2, offset(rs1)
            rs2 = parse_register(operands[0].rstrip(","))
            offset_rs1 = operands[1]
            # Parse offset(rs1)
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (imem {address}) (SW {rs2} {rs1} {offset}))"
            else:
                raise ValueError(f"Invalid SW operands: {operands}")

        elif mnemonic == "LW":
            # LW rd, offset(rs1)
            rd = parse_register(operands[0].rstrip(","))
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (imem {address}) (LW {rd} {rs1} {offset}))"
            else:
                raise ValueError(f"Invalid LW operands: {operands}")

        elif mnemonic == "JAL":
            # JAL rd, offset  or JAL offset (pseudo)
            if len(operands) == 1:
                # Pseudo: JAL offset -> JAL x0, offset
                offset = parse_immediate(operands[0])
                egg = f"(set (imem {address}) (JAL 0 {offset}))"
            else:
                rd = parse_register(operands[0].rstrip(","))
                offset = parse_immediate(operands[1])
                egg = f"(set (imem {address}) (JAL {rd} {offset}))"

        elif mnemonic == "J":
            # J offset (pseudo for JAL x0, offset)
            offset = parse_immediate(operands[0])
            egg = f"(set (imem {address}) (JAL 0 {offset}))"

        elif mnemonic == "LI":
            # LI rd, imm (pseudo for ADDI rd, x0, imm)
            rd = parse_register(operands[0].rstrip(","))
            imm = parse_immediate(operands[1])
            egg = f"(set (imem {address}) (ADDI {rd} 0 {imm}))"

        elif mnemonic == "MV":
            # MV rd, rs1 (pseudo for ADDI rd, rs1, 0)
            rd = parse_register(operands[0].rstrip(","))
            rs1 = parse_register(operands[1])
            egg = f"(set (imem {address}) (ADDI {rd} {rs1} 0))"

        elif mnemonic == "RET":
            # RET (pseudo for JALR x0, x1, 0)
            egg = f"(set (imem {address}) (JALR 0 1 0))"

        else:
            # Unknown instruction, skip
            return None

        return (address, egg)

    except (ValueError, IndexError) as e:
        print(f"Error parsing line '{line}': {e}", file=sys.stderr)
        return None


def parse_asm_file(
    filepath: str, max_lines: Optional[int] = None
) -> List[Tuple[int, str]]:
    """Parse the .asm file and return list of (address, egg_instruction)."""
    instructions = []

    with open(filepath, "r") as f:
        for line_num, line in enumerate(f):
            if max_lines and line_num >= max_lines:
                break

            result = parse_instruction(line)
            if result:
                instructions.append(result)

    return instructions


def main():
    if len(sys.argv) != 3:
        print("Usage: python parse_doom_asm.py <asm_file> <output_egg_file>")
        sys.exit(1)

    asm_file = sys.argv[1]
    output_file = sys.argv[2]

    # Parse instructions
    instructions = parse_asm_file(asm_file)

    # Write to output file
    with open(output_file, "w") as f:
        f.write("; DOOM RISC-V instructions in egglog format\n")
        f.write("; Auto-generated from doomgeneric_riscv.asm\n\n")

        for addr, egg_instr in instructions:
            f.write(f"{egg_instr}\n")

    print(f"Parsed {len(instructions)} instructions to {output_file}")


if __name__ == "__main__":
    main()
