# DoomedEgg Updates Summary

## Changes Made

### 1. Updated `scripts/parse_doom_asm.py`
- **Changed address handling**: Modified to keep actual memory addresses (0x80000000-based) instead of converting to 0-based addresses
- **Fixed offset calculations**: Updated branch and jump target calculations to use correct relative offsets
- **Updated instruction format**: Changed from `(set (imem ...) ...)` to `(set (mem ...) (Instruction ...)` to match the MemoryValue datatype

### 2. Updated `riscv.egg`
- **Changed initial PC**: Modified from `(set (pc) 0)` to `(set (pc) 2147483648)` (0x80000000 in decimal)
- **Added ECALL/EBREAK documentation**: Added comments explaining that ECALL and EBREAK have no default execution rules and applications should define their own handlers

### 3. Updated `doom.egg`
- **Regenerated with correct addresses**: All instructions now load at 0x80000000+ addresses
- **Added include statement**: Added `(include "riscv.egg")` at the top
- **Added ECALL handlers**: Implemented rules for DOOM-specific syscalls:
  - **Syscall 0 (DG_Init)**: NOP - just advances PC
  - **Syscall 1 (DG_DrawFrame)**: Calls `(draw "mem")` to trigger framebuffer rendering via the user-defined command
  - **Syscall 2 (DG_SleepMs)**: NOP - just advances PC
  - **Syscall 3 (DG_GetTicksMs)**: Returns mock value 1000 in register a0
  - **Syscall 4 (DG_GetKey)**: Returns 0 in register a0 (no key pressed)
  - **Syscall 5 (DG_SetWindowTitle)**: NOP - just advances PC

## How It Works

### Memory Layout
- Instructions are now loaded at their actual RISC-V addresses starting at 0x80000000
- The PC starts at 0x80000000 which is the standard RISC-V `_start` address
- Data and framebuffer use the same memory space defined by the `mem` function

### ECALL Handling
Each ECALL instruction is matched based on the syscall number in register a7 (x17):
- Rules check both the PC and the syscall number to determine which handler to execute
- The DG_DrawFrame syscall (a7=1) triggers the user-defined `draw` command
- The `draw` command reads pixel data from the `mem` table and updates the framebuffer

### Integration with User-Defined Draw Command
The existing `DrawCommand` in `src/main.rs`:
1. Iterates over the `mem` table using `for_each_row`
2. Extracts address and pixel value pairs
3. Updates the framebuffer for addresses 1-5000
4. The framebuffer is then rendered by the Iced GUI

## Framebuffer Reading Implementation

### How the Framebuffer Works

1. **DG_ScreenBuffer Pointer**:
   - Stored at memory address `0x810a23d0` (2164925392)
   - Points to a malloc'd buffer containing the actual pixel data
   - The pointer itself is stored in the `mem` table as a Data value

2. **Framebuffer Layout**:
   - Resolution: 640x400 pixels
   - Total pixels: 256,000
   - Bytes per pixel: 4 (RGBA format, stored as `uint32_t`)
   - Total size: 1,024,000 bytes (0xFA000)

3. **Reading Process**:
   - First pass: Read the pointer value from address `0x810a23d0`
   - Second pass: Read pixel data from the address range `[pointer, pointer + 1,024,000)`
   - Pixels are stored sequentially in row-major order

### Updated Components

#### `src/main.rs`
- **DrawCommand**: Now reads DG_ScreenBuffer pointer first, then reads framebuffer data
- **Framebuffer size**: Updated from 5,000 to 256,000 pixels
- **Window resolution**: Changed to 640x400 to match DOOM's native resolution
- **Pixel mapping**: Converts memory addresses to framebuffer indices correctly

## Next Steps
To fully integrate DOOM:
1. ✅ Ensure the framebuffer memory addresses match DOOM's layout - DONE
2. ✅ Implement proper DG_ScreenBuffer pointer handling - DONE
3. Add keyboard input handling for DG_GetKey
4. Implement proper timing for DG_GetTicksMs (could use a counter incremented each instruction)
5. Consider memory size - DOOM uses significant memory that may need optimization
6. Test with actual DOOM execution to verify framebuffer rendering works correctly
