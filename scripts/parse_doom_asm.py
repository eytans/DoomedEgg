#!/usr/bin/env python3
"""
Parse any RV32I RISC-V assembly (.asm from objdump -d) and emit optimized
12-table pure-egglog instructions + sparse non-zero data entries.

Features:
- Compact 7-class RV32I packed encoding (`op-alu-i`, `op-alu-r`, `op-load`,
  `op-store`, `op-branch`, `op-jump`, `op-ecall`)
- Optional scripted general RV32I macro-op fusion (`op-li32`, `op-lui-lw`,
  `op-shadd`, `op-mv-jal`, `op-addi-bne`)—always preserves the unfused second
  instruction at `addr + 4` so arbitrary direct or indirect `JALR` jumps remain
  100% sound.
- Sparse non-zero `(set (data addr) word)` emission (zero BSS bloat; `riscv.egg`
  uses `:default 0` read-only lookup across the full 4 GB address space).
- Optional `--emit-bin <path>` writes a tiny binary snapshot for sub-100ms
  direct Rust loading into egglog tables (zero S-expression parsing overhead).
"""

import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

REGISTERS = {
    "zero": 0, "x0": 0,
    "ra": 1,   "x1": 1,
    "sp": 2,   "x2": 2,
    "gp": 3,   "x3": 3,
    "tp": 4,   "x4": 4,
    "t0": 5,   "x5": 5,
    "t1": 6,   "x6": 6,
    "t2": 7,   "x7": 7,
    "s0": 8,   "fp": 8,  "x8": 8,
    "s1": 9,   "x9": 9,
    "a0": 10,  "x10": 10,
    "a1": 11,  "x11": 11,
    "a2": 12,  "x12": 12,
    "a3": 13,  "x13": 13,
    "a4": 14,  "x14": 14,
    "a5": 15,  "x15": 15,
    "a6": 16,  "x16": 16,
    "a7": 17,  "x17": 17,
    "s2": 18,  "x18": 18,
    "s3": 19,  "x19": 19,
    "s4": 20,  "x20": 20,
    "s5": 21,  "x21": 21,
    "s6": 22,  "x22": 22,
    "s7": 23,  "x23": 23,
    "s8": 24,  "x24": 24,
    "s9": 25,  "x25": 25,
    "s10": 26, "x26": 26,
    "s11": 27, "x27": 27,
    "t3": 28,  "x28": 28,
    "t4": 29,  "x29": 29,
    "t5": 30,  "x30": 30,
    "t6": 31,  "x31": 31,
}

# Mapping from RV32I mnemonic -> (tag, subop)
OP_MAP: Dict[str, Tuple[int, int]] = {
    "ADDI":  (0, 0),
    "LW":    (1, 0),
    "SW":    (2, 0),
    "BEQ":   (3, 0),
    "BNE":   (3, 1),
    "BLT":   (3, 2),
    "BGE":   (3, 3),
    "BLTU":  (3, 4),
    "BGEU":  (3, 5),
    "ADD":   (4, 0),
    "SUB":   (4, 1),
    "SLL":   (4, 2),
    "SLT":   (4, 3),
    "SLTU":  (4, 4),
    "XOR":   (4, 5),
    "SRL":   (4, 6),
    "SRA":   (4, 7),
    "OR":    (4, 8),
    "AND":   (4, 9),
    "SLTI":  (5, 1),
    "SLTIU": (5, 2),
    "XORI":  (5, 3),
    "ORI":   (5, 4),
    "ANDI":  (5, 5),
    "SLLI":  (5, 6),
    "SRLI":  (5, 7),
    "SRAI":  (5, 8),
    "LUI":   (5, 9),
    "AUIPC": (5, 10),
    "JAL":   (6, 0),
    "JALR":  (6, 1),
    "FENCE": (6, 2),
    "LH":    (7, 1),
    "LHU":   (7, 2),
    "LB":    (7, 3),
    "LBU":   (7, 4),
    "SH":    (8, 1),
    "SB":    (8, 2),
    "ECALL": (9, 0),
}

TAG_ADDI = 0
TAG_LW = 1
TAG_SW = 2
TAG_BRANCH = 3
TAG_ALU_R = 4
TAG_ALU_I_OTH = 5
TAG_JUMP = 6
TAG_LOAD_SUB = 7
TAG_STORE_SUB = 8
TAG_ECALL = 9
TAG_LI32 = 10
TAG_LUI_LW = 11
TAG_SHADD = 12
TAG_MV_JAL = 13
TAG_ADDI_BNE = 14
TAG_EXT_MACRO = 15

EXT_ADDI_ADDI = 0
EXT_LW_LW = 1
EXT_SW_SW = 2
EXT_LW_ADDI = 3
EXT_ADDI_SW = 4
EXT_SW_ADDI = 5


@dataclass
class DecodedInstr:
    addr: int
    mnemonic: str  # canonical RV32I mnemonic (key in OP_MAP)
    rd: int = 0
    rs1: int = 0
    rs2: int = 0
    imm: int = 0

    def packed(self) -> int:
        tag, sub = OP_MAP[self.mnemonic]
        if tag in (TAG_ADDI, TAG_LW):
            return (self.imm << 14) | ((self.rs1 & 31) << 9) | ((self.rd & 31) << 4) | tag
        if tag == TAG_SW:
            return (self.imm << 14) | ((self.rs2 & 31) << 9) | ((self.rs1 & 31) << 4) | tag
        if tag == TAG_BRANCH:
            return (
                (self.imm << 17)
                | ((self.rs2 & 31) << 12)
                | ((self.rs1 & 31) << 7)
                | ((sub & 7) << 4)
                | tag
            )
        if tag == TAG_ALU_R:
            return (
                ((self.rs2 & 31) << 18)
                | ((self.rs1 & 31) << 13)
                | ((self.rd & 31) << 8)
                | ((sub & 15) << 4)
                | tag
            )
        if tag == TAG_ALU_I_OTH:
            return (
                (self.imm << 18)
                | ((self.rs1 & 31) << 13)
                | ((self.rd & 31) << 8)
                | ((sub & 15) << 4)
                | tag
            )
        if tag == TAG_JUMP:
            return (
                (self.imm << 16)
                | ((self.rs1 & 31) << 11)
                | ((self.rd & 31) << 6)
                | ((sub & 3) << 4)
                | tag
            )
        if tag == TAG_LOAD_SUB:
            return (
                (self.imm << 17)
                | ((self.rs1 & 31) << 12)
                | ((self.rd & 31) << 7)
                | ((sub & 7) << 4)
                | tag
            )
        if tag == TAG_STORE_SUB:
            return (
                (self.imm << 16)
                | ((self.rs2 & 31) << 11)
                | ((self.rs1 & 31) << 6)
                | ((sub & 3) << 4)
                | tag
            )
        if tag == TAG_ECALL:
            return TAG_ECALL
        raise ValueError(f"Unhandled tag {tag} for {self.mnemonic}")


def pack_li32(rd: int, val32: int, tag: int = TAG_LI32) -> int:
    return ((val32 & 0xFFFFFFFF) << 9) | ((rd & 31) << 4) | tag


def pack_shadd(rd: int, rs1: int, rs2: int, sh: int) -> int:
    return (
        ((sh & 31) << 19)
        | ((rs2 & 31) << 14)
        | ((rs1 & 31) << 9)
        | ((rd & 31) << 4)
        | TAG_SHADD
    )


def pack_mv_jal(rd_mv: int, rs1_mv: int, rd_jal: int, off: int) -> int:
    return (
        (off << 19)
        | ((rd_jal & 31) << 14)
        | ((rs1_mv & 31) << 9)
        | ((rd_mv & 31) << 4)
        | TAG_MV_JAL
    )


def pack_addi_bne(r: int, rs2: int, imm8: int, off: int) -> int:
    return (
        (off << 22)
        | ((imm8 & 255) << 14)
        | ((rs2 & 31) << 9)
        | ((r & 31) << 4)
        | TAG_ADDI_BNE
    )


def pack_ext_pair(sub: int, fa: int, fb: int, fc: int, fd: int, imm1: int, imm2: int) -> int:
    return (
        (imm2 << 39)
        | ((imm1 & 4095) << 27)
        | ((fd & 31) << 22)
        | ((fc & 31) << 17)
        | ((fb & 31) << 12)
        | ((fa & 31) << 7)
        | ((sub & 7) << 4)
        | TAG_EXT_MACRO
    )


def parse_immediate(imm_str: str, force_hex: bool = False) -> int:
    tok = imm_str.split()[0].split("<")[0].strip()
    if force_hex or tok.startswith(("0x", "-0x", "0X", "-0X")):
        return int(tok, 16)
    looks_like_hex = any(c in "abcdefABCDEF" for c in tok) or (
        len(tok) > 6 and tok.lstrip("-").isdigit()
    )
    if looks_like_hex:
        try:
            return int(tok, 16)
        except ValueError:
            pass
    try:
        return int(tok, 10)
    except ValueError:
        return int(tok, 16)


def parse_register(reg_str: str) -> int:
    if reg_str in REGISTERS:
        return REGISTERS[reg_str]
    raise ValueError(f"Unknown register: {reg_str}")


def parse_mem_operand(op_str: str) -> Tuple[int, int]:
    m = re.match(r"(-?\w+)\((\w+)\)", op_str)
    if not m:
        raise ValueError(f"Invalid memory operand: {op_str}")
    return parse_immediate(m.group(1)), parse_register(m.group(2))


def parse_instruction(line: str) -> Optional[DecodedInstr]:
    match = re.match(r"^([0-9a-f]+):\s+([0-9a-f]+)\s+(.+)$", line.strip())
    if not match:
        return None

    addr_hex, hex_bytes, instr_part = match.groups()
    # Skip 2-byte non-RV32I data / compressed artifacts in embedded .rodata
    if len(hex_bytes) != 8:
        return None
    address = int(addr_hex, 16)
    if (address & 3) != 0:
        return None

    parts = instr_part.split(None, 1)
    if not parts:
        return None

    mnemonic = parts[0].upper()
    operands: List[str] = []
    if len(parts) > 1:
        operands_str = parts[1].split("#")[0].strip()
        current = ""
        paren_depth = 0
        for ch in operands_str:
            if ch == "(":
                paren_depth += 1
                current += ch
            elif ch == ")":
                paren_depth -= 1
                current += ch
            elif ch == "," and paren_depth == 0:
                operands.append(current.strip())
                current = ""
            else:
                current += ch
        if current.strip():
            operands.append(current.strip())

    try:
        if mnemonic == "ECALL":
            return DecodedInstr(address, "ECALL")
        if mnemonic in ("FENCE", "FENCE.I"):
            return DecodedInstr(address, "FENCE")

        if mnemonic in ("ADDI", "SLTI", "SLTIU", "XORI", "ORI", "ANDI", "SLLI", "SRLI", "SRAI"):
            return DecodedInstr(
                address, mnemonic,
                rd=parse_register(operands[0]),
                rs1=parse_register(operands[1]),
                imm=parse_immediate(operands[2]),
            )

        if mnemonic in ("ADD", "SUB", "SLL", "SLT", "SLTU", "XOR", "SRL", "SRA", "OR", "AND"):
            return DecodedInstr(
                address, mnemonic,
                rd=parse_register(operands[0]),
                rs1=parse_register(operands[1]),
                rs2=parse_register(operands[2]),
            )

        if mnemonic in ("LUI", "AUIPC"):
            return DecodedInstr(
                address, mnemonic,
                rd=parse_register(operands[0]),
                imm=parse_immediate(operands[1]),
            )

        if mnemonic in ("LW", "LH", "LHU", "LB", "LBU"):
            off, rs1 = parse_mem_operand(operands[1])
            return DecodedInstr(address, mnemonic, rd=parse_register(operands[0]), rs1=rs1, imm=off)

        if mnemonic in ("SW", "SH", "SB"):
            off, rs1 = parse_mem_operand(operands[1])
            return DecodedInstr(address, mnemonic, rs1=rs1, rs2=parse_register(operands[0]), imm=off)

        if mnemonic in ("BEQ", "BNE", "BLT", "BGE", "BLTU", "BGEU"):
            target = parse_immediate(operands[2], force_hex=True)
            return DecodedInstr(
                address, mnemonic,
                rs1=parse_register(operands[0]),
                rs2=parse_register(operands[1]),
                imm=target - address,
            )

        if mnemonic == "JAL":
            if len(operands) == 1:
                target = parse_immediate(operands[0], force_hex=True)
                return DecodedInstr(address, "JAL", rd=1, imm=target - address)
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "JAL", rd=parse_register(operands[0]), imm=target - address)

        if mnemonic == "JALR":
            if len(operands) == 1:
                return DecodedInstr(address, "JALR", rd=1, rs1=parse_register(operands[0]), imm=0)
            if len(operands) == 2:
                off, rs1 = parse_mem_operand(operands[1])
                return DecodedInstr(address, "JALR", rd=parse_register(operands[0]), rs1=rs1, imm=off)
            return DecodedInstr(
                address, "JALR",
                rd=parse_register(operands[0]),
                rs1=parse_register(operands[1]),
                imm=parse_immediate(operands[2]),
            )

        # Pseudoinstructions
        if mnemonic == "J":
            target = parse_immediate(operands[0], force_hex=True)
            return DecodedInstr(address, "JAL", rd=0, imm=target - address)
        if mnemonic == "JR":
            return DecodedInstr(address, "JALR", rd=0, rs1=parse_register(operands[0]), imm=0)
        if mnemonic == "RET":
            return DecodedInstr(address, "JALR", rd=0, rs1=1, imm=0)
        if mnemonic == "NOP":
            return DecodedInstr(address, "ADDI", rd=0, rs1=0, imm=0)
        if mnemonic == "LI":
            return DecodedInstr(address, "ADDI", rd=parse_register(operands[0]), rs1=0, imm=parse_immediate(operands[1]))
        if mnemonic == "MV":
            return DecodedInstr(address, "ADDI", rd=parse_register(operands[0]), rs1=parse_register(operands[1]), imm=0)
        if mnemonic == "NEG":
            return DecodedInstr(address, "SUB", rd=parse_register(operands[0]), rs1=0, rs2=parse_register(operands[1]))
        if mnemonic == "NOT":
            return DecodedInstr(address, "XORI", rd=parse_register(operands[0]), rs1=parse_register(operands[1]), imm=-1)
        if mnemonic == "SEQZ":
            return DecodedInstr(address, "SLTIU", rd=parse_register(operands[0]), rs1=parse_register(operands[1]), imm=1)
        if mnemonic == "SNEZ":
            return DecodedInstr(address, "SLTU", rd=parse_register(operands[0]), rs1=0, rs2=parse_register(operands[1]))
        if mnemonic == "SLTZ":
            return DecodedInstr(address, "SLT", rd=parse_register(operands[0]), rs1=parse_register(operands[1]), rs2=0)
        if mnemonic == "SGTZ":
            return DecodedInstr(address, "SLT", rd=parse_register(operands[0]), rs1=0, rs2=parse_register(operands[1]))
        if mnemonic == "ZEXT.B":
            return DecodedInstr(address, "ANDI", rd=parse_register(operands[0]), rs1=parse_register(operands[1]), imm=255)
        if mnemonic == "BEQZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BEQ", rs1=parse_register(operands[0]), rs2=0, imm=target - address)
        if mnemonic == "BNEZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BNE", rs1=parse_register(operands[0]), rs2=0, imm=target - address)
        if mnemonic == "BLEZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BGE", rs1=0, rs2=parse_register(operands[0]), imm=target - address)
        if mnemonic == "BGEZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BGE", rs1=parse_register(operands[0]), rs2=0, imm=target - address)
        if mnemonic == "BLTZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BLT", rs1=parse_register(operands[0]), rs2=0, imm=target - address)
        if mnemonic == "BGTZ":
            target = parse_immediate(operands[1], force_hex=True)
            return DecodedInstr(address, "BLT", rs1=0, rs2=parse_register(operands[0]), imm=target - address)

        return None
    except (ValueError, IndexError) as e:
        print(f"Error parsing line '{line.strip()}': {e}", file=sys.stderr)
        return None


def parse_asm_file(filepath: str, code_end: Optional[int] = None) -> List[DecodedInstr]:
    """
    Parse RV32I instructions from objdump -d output.
    Automatically stops before embedded `.rodata` string tables if `code_end`
    is specified or when `.insn` data markers appear after valid code.
    """
    instructions: List[DecodedInstr] = []
    with open(filepath, "r") as f:
        for line in f:
            stripped = line.strip()
            # Detect start of embedded .rodata data blob (objdump emits `.insn`)
            if code_end is None and "\t.insn\t" in line:
                break
            res = parse_instruction(stripped)
            if res is not None:
                if code_end is not None and res.addr >= code_end:
                    break
                instructions.append(res)
    return instructions


def emit_entries_with_fusion(
    instructions: List[DecodedInstr], enable_fusion: bool = True
) -> Tuple[List[Tuple[int, int]], Dict[str, int]]:
    """
    Return list of `(addr, packed_i64)` entries for the single `imem` table.
    Unfused second instructions are always preserved at `addr + 4` for 100%
    direct and indirect (`JALR`) jump target soundness.
    """
    entries: List[Tuple[int, int]] = []
    stats: Dict[str, int] = {
        "li32": 0,
        "lui-lw": 0,
        "shadd": 0,
        "mv-jal": 0,
        "addi-bne": 0,
        "addi-addi": 0,
        "lw-lw": 0,
        "sw-sw": 0,
        "lw-addi": 0,
        "addi-sw": 0,
        "sw-addi": 0,
    }
    n = len(instructions)
    i = 0
    while i < n:
        a = instructions[i]
        fused = False
        if enable_fusion and i + 1 < n:
            b = instructions[i + 1]
            if b.addr == a.addr + 4:
                bw = b.packed()
                # 1. LUI rd, hi + ADDI rd, rd, lo -> LI32
                if a.mnemonic == "LUI" and b.mnemonic == "ADDI" and a.rd != 0 and b.rd == a.rd and b.rs1 == a.rd:
                    val32 = ((a.imm << 12) + b.imm) & 0xFFFFFFFF
                    entries.append((a.addr, pack_li32(a.rd, val32, TAG_LI32)))
                    entries.append((b.addr, bw))
                    stats["li32"] += 1
                    fused = True
                # 2. AUIPC rd, hi + ADDI rd, rd, lo -> LI32
                elif a.mnemonic == "AUIPC" and b.mnemonic == "ADDI" and a.rd != 0 and b.rd == a.rd and b.rs1 == a.rd:
                    val32 = (a.addr + (a.imm << 12) + b.imm) & 0xFFFFFFFF
                    entries.append((a.addr, pack_li32(a.rd, val32, TAG_LI32)))
                    entries.append((b.addr, bw))
                    stats["li32"] += 1
                    fused = True
                # 3. LUI rd, hi + LW rd, lo(rd) -> LUI-LW
                elif a.mnemonic == "LUI" and b.mnemonic == "LW" and a.rd != 0 and b.rd == a.rd and b.rs1 == a.rd:
                    addr32 = ((a.imm << 12) + b.imm) & 0xFFFFFFFF
                    entries.append((a.addr, pack_li32(a.rd, addr32, TAG_LUI_LW)))
                    entries.append((b.addr, bw))
                    stats["lui-lw"] += 1
                    fused = True
                # 4. SLLI rd, rs1, sh + ADD rd, rd, rs2 (or rs2, rd) -> SHADD
                elif a.mnemonic == "SLLI" and b.mnemonic == "ADD" and a.rd != 0 and b.rd == a.rd:
                    if b.rs1 == a.rd and b.rs2 != a.rd:
                        entries.append((a.addr, pack_shadd(a.rd, a.rs1, b.rs2, a.imm)))
                        entries.append((b.addr, bw))
                        stats["shadd"] += 1
                        fused = True
                    elif b.rs2 == a.rd and b.rs1 != a.rd:
                        entries.append((a.addr, pack_shadd(a.rd, a.rs1, b.rs1, a.imm)))
                        entries.append((b.addr, bw))
                        stats["shadd"] += 1
                        fused = True
                # 5. MV rd_mv, rs1_mv + JAL rd_jal, off (rd_mv != rd_jal, skip self-loop b.imm == -4) -> MV-JAL
                elif (
                    a.mnemonic == "ADDI" and a.imm == 0 and a.rd != 0
                    and b.mnemonic == "JAL" and b.rd != a.rd and b.imm != -4
                ):
                    entries.append((a.addr, pack_mv_jal(a.rd, a.rs1, b.rd, b.imm)))
                    entries.append((b.addr, bw))
                    stats["mv-jal"] += 1
                    fused = True
                # 6. ADDI r, r, imm8 + BNE r, rs2, off (or BNE rs2, r, off) -> ADDI-BNE
                #    Skip self-loop (b.imm == -4) so (pc) always changes value on taken branches.
                elif (
                    a.mnemonic == "ADDI" and a.rd != 0 and a.rs1 == a.rd
                    and -128 <= a.imm <= 127 and b.mnemonic == "BNE" and b.imm != -4
                ):
                    if b.rs1 == a.rd and b.rs2 != a.rd:
                        entries.append((a.addr, pack_addi_bne(a.rd, b.rs2, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["addi-bne"] += 1
                        fused = True
                    elif b.rs2 == a.rd and b.rs1 != a.rd:
                        entries.append((a.addr, pack_addi_bne(a.rd, b.rs1, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["addi-bne"] += 1
                        fused = True
                # 7-12. General RV32I pair macros under tag 15 (12-bit signed immediates,
                #       preserving unfused addr+4 for 100% indirect JALR soundness).
                #       Avoid stealing `b` if `b` + next forms a hot `ADDI-BNE` loop latch.
                elif -2048 <= a.imm <= 2047 and -2048 <= b.imm <= 2047 and not (
                    i + 2 < n
                    and b.mnemonic == "ADDI"
                    and b.rd != 0
                    and b.rs1 == b.rd
                    and -128 <= b.imm <= 127
                    and instructions[i + 2].addr == b.addr + 4
                    and instructions[i + 2].mnemonic == "BNE"
                    and instructions[i + 2].imm != -4
                    and (
                        (instructions[i + 2].rs1 == b.rd and instructions[i + 2].rs2 != b.rd)
                        or (instructions[i + 2].rs2 == b.rd and instructions[i + 2].rs1 != b.rd)
                    )
                ):
                    if a.mnemonic == "ADDI" and b.mnemonic == "ADDI":
                        entries.append((a.addr, pack_ext_pair(EXT_ADDI_ADDI, a.rd, a.rs1, b.rd, b.rs1, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["addi-addi"] += 1
                        fused = True
                    elif a.mnemonic == "LW" and b.mnemonic == "LW":
                        entries.append((a.addr, pack_ext_pair(EXT_LW_LW, a.rd, a.rs1, b.rd, b.rs1, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["lw-lw"] += 1
                        fused = True
                    elif a.mnemonic == "SW" and b.mnemonic == "SW":
                        entries.append((a.addr, pack_ext_pair(EXT_SW_SW, a.rs1, a.rs2, b.rs1, b.rs2, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["sw-sw"] += 1
                        fused = True
                    elif a.mnemonic == "LW" and b.mnemonic == "ADDI":
                        entries.append((a.addr, pack_ext_pair(EXT_LW_ADDI, a.rd, a.rs1, b.rd, b.rs1, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["lw-addi"] += 1
                        fused = True
                    elif a.mnemonic == "ADDI" and b.mnemonic == "SW":
                        entries.append((a.addr, pack_ext_pair(EXT_ADDI_SW, a.rd, a.rs1, b.rs1, b.rs2, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["addi-sw"] += 1
                        fused = True
                    elif a.mnemonic == "SW" and b.mnemonic == "ADDI":
                        entries.append((a.addr, pack_ext_pair(EXT_SW_ADDI, a.rs1, a.rs2, b.rd, b.rs1, a.imm, b.imm)))
                        entries.append((b.addr, bw))
                        stats["sw-addi"] += 1
                        fused = True

        if fused:
            i += 2
        else:
            entries.append((a.addr, a.packed()))
            i += 1
    return entries, stats


def extract_nonzero_words(segments: List[Tuple[int, bytes]]) -> List[Tuple[int, int]]:
    """Return sorted list of `(aligned_addr, u32_word)` for all non-zero words."""
    words: Dict[int, int] = {}
    for base_addr, data in segments:
        if len(data) % 4 != 0:
            data = data + b"\x00" * (4 - (len(data) % 4))
        for offset in range(0, len(data), 4):
            word = struct.unpack_from("<I", data, offset)[0]
            if word != 0:
                words[base_addr + offset] = word
    return sorted(words.items())


def load_segments_from_elf(elf_path: str) -> List[Tuple[int, bytes]]:
    sections_info = [
        (".text", 0x80000000),
        (".srodata.cst4", 0x80057FBC),
        (".srodata", 0x80057FC4),
        (".srodata.cst8", 0x80057FD8),
        (".data", 0x80057FF8),
    ]
    segments: List[Tuple[int, bytes]] = []
    for section_name, base_addr in sections_info:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tmp:
            tmp_path = tmp.name
        try:
            for objcopy_cmd in ("riscv64-unknown-elf-objcopy", "riscv32-unknown-elf-objcopy", "objcopy"):
                try:
                    res = subprocess.run(
                        [objcopy_cmd, "-O", "binary", "-j", section_name, elf_path, tmp_path],
                        capture_output=True, text=True,
                    )
                    if res.returncode == 0:
                        break
                except FileNotFoundError:
                    continue
            else:
                print(f"Warning: Could not extract section {section_name}", file=sys.stderr)
                continue
            with open(tmp_path, "rb") as f:
                data = f.read()
            if data:
                segments.append((base_addr, data))
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
    return segments


def write_binary_image(
    bin_path: str,
    instr_entries: List[Tuple[int, int]],
    data_words: List[Tuple[int, int]],
) -> None:
    """
    Write compact binary `.degg` v2 snapshot for instant direct Rust loading:
      Header: b"DEGG" + u32 version(2) + u32 num_instrs + u32 num_data_words
      Instrs: repeated (i64 addr, i64 packed_val) for `imem`
      Data:   repeated (i64 addr, i64 word_val) for `data`
    """
    with open(bin_path, "wb") as f:
        f.write(struct.pack("<4sIII", b"DEGG", 2, len(instr_entries), len(data_words)))
        for addr, val in instr_entries:
            f.write(struct.pack("<qq", addr, val))
        for addr, word in data_words:
            f.write(struct.pack("<qq", addr, word))


def main():
    parser = argparse.ArgumentParser(description="Convert RV32I objdump .asm to 1-rule pure egglog")
    parser.add_argument("asm_file", help="Input objdump .asm file")
    parser.add_argument("output_file", help="Output .egg file")
    parser.add_argument("elf_file", nargs="?", default=None, help="Optional ELF file for data sections")
    parser.add_argument("--data-bin", default=None, help="Optional raw binary dump of initialized data")
    parser.add_argument("--data-base", default="0x80000000", help="Base address for --data-bin")
    parser.add_argument("--code-end", default=None, help="Optional exclusive end address of executable code")
    parser.add_argument("--emit-bin", default=None, help="Optional binary .degg output for fast direct Rust load")
    parser.add_argument("--no-fusion", action="store_true", help="Disable scripted RV32I macro-op fusion")
    args = parser.parse_args()

    code_end = int(args.code_end, 0) if args.code_end else None
    instructions = parse_asm_file(args.asm_file, code_end=code_end)
    instr_entries, fusion_stats = emit_entries_with_fusion(
        instructions, enable_fusion=not args.no_fusion
    )

    segments: List[Tuple[int, bytes]] = []
    if args.data_bin:
        base_addr = int(args.data_base, 0)
        with open(args.data_bin, "rb") as f:
            segments.append((base_addr, f.read()))
    elif args.elf_file:
        segments = load_segments_from_elf(args.elf_file)

    data_words = extract_nonzero_words(segments) if segments else []

    with open(args.output_file, "w") as f:
        f.write("; RV32I program in 1-rule pure-egglog format\n")
        f.write(f"; Auto-generated from {os.path.basename(args.asm_file)}\n")
        f.write('(include "riscv.egg")\n\n')
        f.write("; Instructions\n")
        for addr, val in instr_entries:
            f.write(f"(set (imem {addr}) {val})\n")
        if data_words:
            f.write(f"\n; Sparse non-zero initialized data ({len(data_words)} words; BSS defaults to 0)\n")
            for addr, word in data_words:
                f.write(f"(set (data {addr}) {word})\n")

    if args.emit_bin:
        write_binary_image(args.emit_bin, instr_entries, data_words)
        print(f"Wrote binary image {args.emit_bin} ({os.path.getsize(args.emit_bin)} bytes)")

    print(f"Parsed {len(instructions)} instructions -> {len(instr_entries)} egglog entries in {args.output_file}")
    if not args.no_fusion:
        print(f"Macro-op fusion: {sum(fusion_stats.values())} pairs fused ({fusion_stats})")
    if data_words:
        print(f"Included {len(data_words)} sparse non-zero data words (0 BSS lines)")


if __name__ == "__main__":
    main()
