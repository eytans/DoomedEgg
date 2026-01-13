#!/usr/bin/env python3
"""
Script to parse RISC-V assembly (.asm) file and convert to .egg format instructions.
"""

import re
import sys
from typing import Dict, List, Optional, Tuple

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
    address = int(addr_hex, 16)  # Keep actual address (0x80000000-based)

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
        # ============================================================================
        # System Instructions
        # ============================================================================
        if mnemonic == "ECALL":
            # ECALL - no operands
            egg = f"(set (mem {address}) (Instruction (ECALL)))"

        elif mnemonic == "EBREAK":
            # EBREAK - no operands
            egg = f"(set (mem {address}) (Instruction (EBREAK)))"

        # ============================================================================
        # Integer Register-Immediate Instructions
        # ============================================================================
        elif mnemonic == "ADDI":
            # ADDI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"ADDI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (ADDI {rd} {rs1} {imm})))"

        elif mnemonic == "SLTI":
            # SLTI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"SLTI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLTI {rd} {rs1} {imm})))"

        elif mnemonic == "SLTIU":
            # SLTIU rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"SLTIU expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLTIU {rd} {rs1} {imm})))"

        elif mnemonic == "XORI":
            # XORI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"XORI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (XORI {rd} {rs1} {imm})))"

        elif mnemonic == "ORI":
            # ORI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"ORI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (ORI {rd} {rs1} {imm})))"

        elif mnemonic == "ANDI":
            # ANDI rd, rs1, imm
            if len(operands) != 3:
                raise ValueError(f"ANDI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            imm = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (ANDI {rd} {rs1} {imm})))"

        elif mnemonic == "SLLI":
            # SLLI rd, rs1, shamt
            if len(operands) != 3:
                raise ValueError(f"SLLI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            shamt = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLLI {rd} {rs1} {shamt})))"

        elif mnemonic == "SRLI":
            # SRLI rd, rs1, shamt
            if len(operands) != 3:
                raise ValueError(f"SRLI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            shamt = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (SRLI {rd} {rs1} {shamt})))"

        elif mnemonic == "SRAI":
            # SRAI rd, rs1, shamt
            if len(operands) != 3:
                raise ValueError(f"SRAI expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            shamt = parse_immediate(operands[2])
            egg = f"(set (mem {address}) (Instruction (SRAI {rd} {rs1} {shamt})))"

        # ============================================================================
        # Integer Register-Register Instructions
        # ============================================================================
        elif mnemonic == "ADD":
            # ADD rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"ADD expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (ADD {rd} {rs1} {rs2})))"

        elif mnemonic == "SUB":
            # SUB rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SUB expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SUB {rd} {rs1} {rs2})))"

        elif mnemonic == "SLL":
            # SLL rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SLL expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLL {rd} {rs1} {rs2})))"

        elif mnemonic == "SLT":
            # SLT rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SLT expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLT {rd} {rs1} {rs2})))"

        elif mnemonic == "SLTU":
            # SLTU rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SLTU expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SLTU {rd} {rs1} {rs2})))"

        elif mnemonic == "XOR":
            # XOR rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"XOR expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (XOR {rd} {rs1} {rs2})))"

        elif mnemonic == "SRL":
            # SRL rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SRL expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SRL {rd} {rs1} {rs2})))"

        elif mnemonic == "SRA":
            # SRA rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"SRA expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (SRA {rd} {rs1} {rs2})))"

        elif mnemonic == "OR":
            # OR rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"OR expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (OR {rd} {rs1} {rs2})))"

        elif mnemonic == "AND":
            # AND rd, rs1, rs2
            if len(operands) != 3:
                raise ValueError(f"AND expects 3 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            rs2 = parse_register(operands[2])
            egg = f"(set (mem {address}) (Instruction (AND {rd} {rs1} {rs2})))"

        # ============================================================================
        # Upper Immediate Instructions
        # ============================================================================
        elif mnemonic == "LUI":
            # LUI rd, imm
            if len(operands) != 2:
                raise ValueError(f"LUI expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            imm = parse_immediate(operands[1])
            egg = f"(set (mem {address}) (Instruction (LUI {rd} {imm})))"

        elif mnemonic == "AUIPC":
            # AUIPC rd, imm
            if len(operands) != 2:
                raise ValueError(f"AUIPC expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            imm = parse_immediate(operands[1])
            egg = f"(set (mem {address}) (Instruction (AUIPC {rd} {imm})))"

        # ============================================================================
        # Load Instructions
        # ============================================================================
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
                egg = f"(set (mem {address}) (Instruction (LW {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid LW operands: {operands}")

        elif mnemonic == "LH":
            # LH rd, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"LH expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (LH {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid LH operands: {operands}")

        elif mnemonic == "LHU":
            # LHU rd, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"LHU expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (LHU {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid LHU operands: {operands}")

        elif mnemonic == "LB":
            # LB rd, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"LB expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (LB {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid LB operands: {operands}")

        elif mnemonic == "LBU":
            # LBU rd, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"LBU expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (LBU {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid LBU operands: {operands}")

        # ============================================================================
        # Store Instructions
        # ============================================================================
        elif mnemonic == "SW":
            # SW rs2, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"SW expects 2 operands, got {len(operands)}")
            rs2 = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (SW {rs2} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid SW operands: {operands}")

        elif mnemonic == "SH":
            # SH rs2, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"SH expects 2 operands, got {len(operands)}")
            rs2 = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (SH {rs2} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid SH operands: {operands}")

        elif mnemonic == "SB":
            # SB rs2, offset(rs1)
            if len(operands) != 2:
                raise ValueError(f"SB expects 2 operands, got {len(operands)}")
            rs2 = parse_register(operands[0])
            offset_rs1 = operands[1]
            offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
            if offset_match:
                offset = parse_immediate(offset_match.group(1))
                rs1 = parse_register(offset_match.group(2))
                egg = f"(set (mem {address}) (Instruction (SB {rs2} {rs1} {offset})))"
            else:
                raise ValueError(f"Invalid SB operands: {operands}")

        # ============================================================================
        # Branch Instructions
        # ============================================================================
        elif mnemonic == "BEQ":
            # BEQ rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BEQ expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BEQ {rs1} {rs2} {offset})))"

        elif mnemonic == "BNE":
            # BNE rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BNE expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BNE {rs1} {rs2} {offset})))"

        elif mnemonic == "BLT":
            # BLT rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BLT expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BLT {rs1} {rs2} {offset})))"

        elif mnemonic == "BGE":
            # BGE rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BGE expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BGE {rs1} {rs2} {offset})))"

        elif mnemonic == "BLTU":
            # BLTU rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BLTU expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BLTU {rs1} {rs2} {offset})))"

        elif mnemonic == "BGEU":
            # BGEU rs1, rs2, offset
            if len(operands) != 3:
                raise ValueError(f"BGEU expects 3 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            rs2 = parse_register(operands[1])
            target_addr = parse_immediate(operands[2])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BGEU {rs1} {rs2} {offset})))"

        # ============================================================================
        # Jump Instructions
        # ============================================================================
        elif mnemonic == "JAL":
            # JAL rd, offset  or JAL offset (pseudo for JAL ra, offset)
            # NOTE: When only 1 operand, JAL uses ra (x1) as destination, NOT x0
            # J (jump) is the pseudo that uses x0
            if len(operands) == 1:
                target_addr = parse_immediate(operands[0])
                offset = target_addr - address
                egg = (
                    f"(set (mem {address}) (Instruction (JAL 1 {offset})))"  # rd=1 (ra)
                )
            elif len(operands) == 2:
                rd = parse_register(operands[0])
                target_addr = parse_immediate(operands[1])
                offset = target_addr - address
                egg = f"(set (mem {address}) (Instruction (JAL {rd} {offset})))"
            else:
                raise ValueError(f"JAL expects 1 or 2 operands, got {len(operands)}")

        elif mnemonic == "JALR":
            # JALR rd, offset(rs1)  or  JALR rs1 (pseudo for JALR ra, 0(rs1))
            # NOTE: When only 1 operand, JALR uses ra (x1) as destination
            # JR (jump register) is the pseudo that uses x0
            if len(operands) == 1:
                rs1 = parse_register(operands[0])
                egg = (
                    f"(set (mem {address}) (Instruction (JALR 1 {rs1} 0)))"  # rd=1 (ra)
                )
            elif len(operands) == 2:
                # JALR rd, offset(rs1)
                rd = parse_register(operands[0])
                offset_rs1 = operands[1]
                offset_match = re.match(r"(-?\w+)\((\w+)\)", offset_rs1)
                if offset_match:
                    offset = parse_immediate(offset_match.group(1))
                    rs1 = parse_register(offset_match.group(2))
                    egg = f"(set (mem {address}) (Instruction (JALR {rd} {rs1} {offset})))"
                else:
                    raise ValueError(f"Invalid JALR operands: {operands}")
            elif len(operands) == 3:
                rd = parse_register(operands[0])
                rs1 = parse_register(operands[1])
                offset = parse_immediate(operands[2])
                egg = f"(set (mem {address}) (Instruction (JALR {rd} {rs1} {offset})))"
            else:
                raise ValueError(f"JALR expects 1-3 operands, got {len(operands)}")

        # ============================================================================
        # Pseudo Instructions
        # ============================================================================
        elif mnemonic == "J":
            # J offset (pseudo for JAL x0, offset)
            if len(operands) != 1:
                raise ValueError(f"J expects 1 operand, got {len(operands)}")
            target_addr = parse_immediate(operands[0])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (JAL 0 {offset})))"

        elif mnemonic == "JR":
            # JR rs1 (pseudo for JALR x0, rs1, 0)
            if len(operands) != 1:
                raise ValueError(f"JR expects 1 operand, got {len(operands)}")
            rs1 = parse_register(operands[0])
            egg = f"(set (mem {address}) (Instruction (JALR 0 {rs1} 0)))"

        elif mnemonic == "LI":
            # LI rd, imm (pseudo for ADDI rd, x0, imm)
            if len(operands) != 2:
                raise ValueError(f"LI expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            imm = parse_immediate(operands[1])
            egg = f"(set (mem {address}) (Instruction (ADDI {rd} 0 {imm})))"

        elif mnemonic == "MV":
            # MV rd, rs1 (pseudo for ADDI rd, rs1, 0)
            if len(operands) != 2:
                raise ValueError(f"MV expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (ADDI {rd} {rs1} 0)))"

        elif mnemonic == "RET":
            # RET (pseudo for JALR x0, x1, 0)
            egg = f"(set (mem {address}) (Instruction (JALR 0 1 0)))"

        elif mnemonic == "NOP":
            # NOP (pseudo for ADDI x0, x0, 0)
            egg = f"(set (mem {address}) (Instruction (ADDI 0 0 0)))"

        elif mnemonic == "NEG":
            # NEG rd, rs1 (pseudo for SUB rd, x0, rs1)
            if len(operands) != 2:
                raise ValueError(f"NEG expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (SUB {rd} 0 {rs1})))"

        elif mnemonic == "NOT":
            # NOT rd, rs1 (pseudo for XORI rd, rs1, -1)
            if len(operands) != 2:
                raise ValueError(f"NOT expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (XORI {rd} {rs1} -1)))"

        elif mnemonic == "SEQZ":
            # SEQZ rd, rs1 (pseudo for SLTIU rd, rs1, 1)
            if len(operands) != 2:
                raise ValueError(f"SEQZ expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (SLTIU {rd} {rs1} 1)))"

        elif mnemonic == "SNEZ":
            # SNEZ rd, rs1 (pseudo for SLTU rd, x0, rs1)
            if len(operands) != 2:
                raise ValueError(f"SNEZ expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (SLTU {rd} 0 {rs1})))"

        elif mnemonic == "SLTZ":
            # SLTZ rd, rs1 (pseudo for SLT rd, rs1, x0)
            if len(operands) != 2:
                raise ValueError(f"SLTZ expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (SLT {rd} {rs1} 0)))"

        elif mnemonic == "SGTZ":
            # SGTZ rd, rs1 (pseudo for SLT rd, x0, rs1)
            if len(operands) != 2:
                raise ValueError(f"SGTZ expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (SLT {rd} 0 {rs1})))"

        # Branch pseudos
        elif mnemonic == "BEQZ":
            # BEQZ rs1, offset (pseudo for BEQ rs1, x0, offset)
            if len(operands) != 2:
                raise ValueError(f"BEQZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BEQ {rs1} 0 {offset})))"

        elif mnemonic == "BNEZ":
            # BNEZ rs1, offset (pseudo for BNE rs1, x0, offset)
            if len(operands) != 2:
                raise ValueError(f"BNEZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BNE {rs1} 0 {offset})))"

        elif mnemonic == "BLEZ":
            # BLEZ rs1, offset (pseudo for BGE x0, rs1, offset)
            if len(operands) != 2:
                raise ValueError(f"BLEZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BGE 0 {rs1} {offset})))"

        elif mnemonic == "BGEZ":
            # BGEZ rs1, offset (pseudo for BGE rs1, x0, offset)
            if len(operands) != 2:
                raise ValueError(f"BGEZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BGE {rs1} 0 {offset})))"

        elif mnemonic == "BLTZ":
            # BLTZ rs1, offset (pseudo for BLT rs1, x0, offset)
            if len(operands) != 2:
                raise ValueError(f"BLTZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BLT {rs1} 0 {offset})))"

        elif mnemonic == "BGTZ":
            # BGTZ rs1, offset (pseudo for BLT x0, rs1, offset)
            if len(operands) != 2:
                raise ValueError(f"BGTZ expects 2 operands, got {len(operands)}")
            rs1 = parse_register(operands[0])
            target_addr = parse_immediate(operands[1])
            offset = target_addr - address
            egg = f"(set (mem {address}) (Instruction (BLT 0 {rs1} {offset})))"

        # ============================================================================
        # Fence Instructions (NOPs for now)
        # ============================================================================
        elif mnemonic == "FENCE":
            # FENCE pred, succ - just treat as NOP
            egg = f"(set (mem {address}) (Instruction (FENCE 0 0)))"

        elif mnemonic == "FENCE.I":
            # FENCE.I - just treat as NOP
            egg = f"(set (mem {address}) (Instruction (FENCE_I)))"

        # ============================================================================
        # Zext pseudo (commonly used)
        # ============================================================================
        elif mnemonic == "ZEXT.B":
            # ZEXT.B rd, rs1 (pseudo for ANDI rd, rs1, 255)
            if len(operands) != 2:
                raise ValueError(f"ZEXT.B expects 2 operands, got {len(operands)}")
            rd = parse_register(operands[0])
            rs1 = parse_register(operands[1])
            egg = f"(set (mem {address}) (Instruction (ANDI {rd} {rs1} 255)))"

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


def load_data_sections(elf_path: str) -> List[str]:
    """
    Extract data sections from ELF file and generate egglog memory initialization statements.
    Uses objcopy to extract binary data from each section.
    """
    import os
    import subprocess
    import tempfile

    # Section info: (section_name, start_address, size)
    # From: objdump -h on the ELF file
    # Note: .text is included because string literals are embedded in code section
    sections_info = [
        (".text", 0x80000000, 0x57FBC),  # Text section - includes string literals
        (".srodata.cst4", 0x80057FBC, 8),
        (".srodata", 0x80057FC4, 16),
        (".srodata.cst8", 0x80057FD8, 32),
        (".data", 0x80057FF8, 0xEABC),  # 60092 bytes
    ]

    # BSS section: 0x80066ab4, size 0x103b930 (17MB) - initialized to zero
    bss_start = 0x80066AB4
    bss_size = 0x103B930

    output_lines = []
    output_lines.append(
        "; ============================================================================"
    )
    output_lines.append("; DATA SECTIONS (extracted from ELF)")
    output_lines.append(
        "; ============================================================================"
    )

    for section_name, base_addr, expected_size in sections_info:
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tmp:
                tmp_path = tmp.name

            # Try different objcopy variants
            for objcopy_cmd in [
                "riscv64-unknown-elf-objcopy",
                "riscv32-unknown-elf-objcopy",
                "objcopy",
            ]:
                try:
                    result = subprocess.run(
                        [
                            objcopy_cmd,
                            "-O",
                            "binary",
                            "-j",
                            section_name,
                            elf_path,
                            tmp_path,
                        ],
                        capture_output=True,
                        text=True,
                    )
                    if result.returncode == 0:
                        break
                except FileNotFoundError:
                    continue
            else:
                print(
                    f"Warning: Could not extract section {section_name}",
                    file=sys.stderr,
                )
                continue

            with open(tmp_path, "rb") as f:
                data = f.read()

            os.unlink(tmp_path)

            if len(data) == 0:
                print(f"Warning: Section {section_name} is empty", file=sys.stderr)
                continue

            output_lines.append(
                f"; Section {section_name} at 0x{base_addr:08x}, size {len(data)}"
            )

            # Write word by word (4 bytes at a time)
            for offset in range(0, len(data), 4):
                addr = base_addr + offset
                chunk = data[offset : offset + 4]
                # Pad if necessary
                while len(chunk) < 4:
                    chunk += b"\x00"
                # Little endian word
                word = int.from_bytes(chunk, "little")
                # Convert to signed i64 for egglog
                if word >= 0x80000000:
                    word_signed = word - 0x100000000
                else:
                    word_signed = word
                output_lines.append(f"(set (data {addr}) {word_signed})")

        except Exception as e:
            print(f"Error extracting section {section_name}: {e}", file=sys.stderr)

    # Initialize BSS section to zero
    # BSS is very large (17MB = 4M+ words), so we need to be strategic
    # Only initialize a subset for now - the most commonly accessed areas
    output_lines.append("")
    output_lines.append(
        "; ============================================================================"
    )
    output_lines.append("; BSS SECTION (initialized to zero)")
    output_lines.append(
        f"; Full BSS: 0x{bss_start:08x} - 0x{bss_start + bss_size:08x} ({bss_size} bytes)"
    )
    output_lines.append("; Initializing first portion for commonly accessed variables")
    output_lines.append(
        "; ============================================================================"
    )

    # Initialize full BSS section
    # This is large (~4M entries) but necessary for correct execution
    bss_init_size = bss_size
    for offset in range(0, bss_init_size, 4):
        addr = bss_start + offset
        output_lines.append(f"(set (data {addr}) 0)")

    print(
        f"Generated {len([l for l in output_lines if l.startswith('(set')])} data/bss entries",
        file=sys.stderr,
    )
    return output_lines


def main():
    if len(sys.argv) < 3:
        print("Usage: python parse_doom_asm.py <asm_file> <output_egg_file> [elf_file]")
        sys.exit(1)

    asm_file = sys.argv[1]
    output_file = sys.argv[2]
    elf_file = sys.argv[3] if len(sys.argv) > 3 else None

    # Parse instructions
    instructions = parse_asm_file(asm_file)

    # Load data sections if ELF file provided
    data_lines = []
    if elf_file:
        data_lines = load_data_sections(elf_file)

    # Write to output file
    with open(output_file, "w") as f:
        f.write("; DOOM RISC-V instructions in egglog format\n")
        f.write("; Auto-generated from doomgeneric_riscv.asm\n")
        f.write('(include "riscv.egg")\n\n')

        # Add DOOM-specific ECALL handlers
        f.write(
            "; ============================================================================\n"
        )
        f.write("; DOOM-specific ECALL handlers\n")
        f.write(
            "; ============================================================================\n"
        )
        f.write("; Handle ECALL based on syscall number in register a7 (x17)\n")
        f.write("; Syscall numbers:\n")
        f.write(";   0 = DG_Init - Initialize display (NOP for now)\n")
        f.write(";   1 = DG_DrawFrame - Draw the frame buffer\n")
        f.write(";   2 = DG_SleepMs - Sleep for milliseconds (NOP for now)\n")
        f.write(
            ";   3 = DG_GetTicksMs - Get ticks in milliseconds (return mock value)\n"
        )
        f.write(";   4 = DG_GetKey - Get keyboard input (return 0 for now)\n")
        f.write(";   5 = DG_SetWindowTitle - Set window title (NOP for now)\n\n")

        # Catch-all ECALL handler - advances PC regardless of syscall number
        # This is needed because the e-graph may have multiple values for reg 17
        f.write("; Catch-all ECALL handler - just advance PC\n")
        f.write("; (Syscall-specific handling can be done by the host application)\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL))))\n")
        f.write("      ((set (pc) (+ current-pc 4))))\n\n")

        # DG_Init (syscall 0)
        f.write("; DG_Init (syscall 0) - Just advance PC\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 0))  ; a7 = 0\n")
        f.write("      ((set (pc) (+ current-pc 4))))\n\n")

        # DG_DrawFrame (syscall 1)
        f.write(
            "; DG_DrawFrame (syscall 1) - Trigger drawing via user-defined function\n"
        )
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 1))  ; a7 = 1\n")
        f.write("      ((set (pc) (+ current-pc 4))))\n")
        f.write('       ; (draw "mem") is called by the host after this rule fires\n\n')

        # DG_SleepMs (syscall 2)
        f.write("; DG_SleepMs (syscall 2) - Just advance PC (no actual sleep)\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 2))  ; a7 = 2\n")
        f.write("      ((set (pc) (+ current-pc 4))))\n\n")

        # DG_GetTicksMs (syscall 3)
        f.write("; DG_GetTicksMs (syscall 3) - Return a mock tick count in a0\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 3))  ; a7 = 3\n")
        f.write("      ((set (pc) (+ current-pc 4))\n")
        f.write("       (set (reg 10) 1000)))  ; a0 = 1000 (mock value)\n\n")

        # DG_GetKey (syscall 4)
        f.write("; DG_GetKey (syscall 4) - Return 0 (no key pressed)\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 4))  ; a7 = 4\n")
        f.write("      ((set (pc) (+ current-pc 4))\n")
        f.write("       (set (reg 10) 0)))  ; a0 = 0\n\n")

        # DG_SetWindowTitle (syscall 5)
        f.write("; DG_SetWindowTitle (syscall 5) - Just advance PC\n")
        f.write("(rule ((= current-pc (pc))\n")
        f.write("       (= (mem current-pc) (Instruction (ECALL)))\n")
        f.write("       (= syscall-num (reg 17))\n")
        f.write("       (= syscall-num 5))  ; a7 = 5\n")
        f.write("      ((set (pc) (+ current-pc 4))))\n\n")

        f.write(
            "; ============================================================================\n"
        )
        f.write("; DOOM Instructions (Auto-generated)\n")
        f.write(
            "; ============================================================================\n\n"
        )

        for addr, egg_instr in instructions:
            f.write(f"{egg_instr}\n")

        # Write data sections AFTER instructions
        # With :merge new, data will overlay instructions at the same addresses
        # This is needed for byte loads from string literals in the text section
        if data_lines:
            f.write("\n")
            for line in data_lines:
                f.write(f"{line}\n")
            f.write("\n")

    print(f"Parsed {len(instructions)} instructions to {output_file}")
    if data_lines:
        data_count = len([l for l in data_lines if l.startswith("(set")])
        print(f"Included {data_count} data/bss memory entries")


if __name__ == "__main__":
    main()
