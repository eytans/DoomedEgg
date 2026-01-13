use egglog::{
    ast::{Expr, Literal},
    CommandOutput, EGraph, Error, UserDefinedCommand,
};
use image::{ImageBuffer, Rgba};
use std::fs;
use std::sync::{Arc, Mutex};

struct DrawCommand {
    framebuffer: Arc<Mutex<Vec<u32>>>,
}

impl UserDefinedCommand for DrawCommand {
    fn update(&self, egraph: &mut EGraph, args: &[Expr]) -> Result<Option<CommandOutput>, Error> {
        let func_name = match args.get(0) {
            Some(Expr::Lit(_, Literal::String(s))) => s.to_string(),
            _ => {
                return Err(Error::BackendError(
                    "Expected string literal as first argument".into(),
                ))
            }
        };

        let mut framebuffer = self.framebuffer.lock().unwrap();

        // DOOM framebuffer specifics:
        // - Resolution: 640x400 = 256,000 pixels
        // - Size: 256,000 * 4 bytes = 1,024,000 bytes
        // - DG_ScreenBuffer pointer stored at 0x810a23d0 (2164925392)
        const SCREEN_WIDTH: usize = 640;
        const SCREEN_HEIGHT: usize = 400;
        const DG_SCREENBUFFER_PTR_ADDR: i64 = 0x810a23d0;

        // Iterate and find the pointer first
        let mut screen_buffer_ptr: Option<i64> = None;
        let res = egraph.for_each_row(&func_name, |vals| {
            if vals.len() >= 2 {
                let addr = egraph.eval_i64(vals[0]);
                if addr == DG_SCREENBUFFER_PTR_ADDR {
                    screen_buffer_ptr = Some(egraph.eval_i64(vals[1]));
                }
            }
        });

        if let Err(e) = res {
            return Err(e);
        }

        // If we found the screen buffer pointer, read the framebuffer
        if let Some(fb_start_addr) = screen_buffer_ptr {
            println!("DG_ScreenBuffer points to: 0x{:x}", fb_start_addr);

            // Now read the actual framebuffer data
            let res = egraph.for_each_row(&func_name, |vals| {
                if vals.len() >= 2 {
                    let addr = egraph.eval_i64(vals[0]);

                    // Check if this address is within the framebuffer range
                    if addr >= fb_start_addr
                        && addr < fb_start_addr + (SCREEN_WIDTH * SCREEN_HEIGHT * 4) as i64
                    {
                        let pixel = egraph.eval_i64(vals[1]);
                        let offset = ((addr - fb_start_addr) / 4) as usize;

                        if offset < SCREEN_WIDTH * SCREEN_HEIGHT {
                            if let Some(elem) = framebuffer.get_mut(offset) {
                                *elem = pixel as u32;
                            }
                        }
                    }
                }
            });

            match res {
                Ok(_) => {
                    let non_zero = framebuffer.iter().filter(|&&x| x != 0).count();
                    println!("Draw command executed - {} non-zero pixels", non_zero);
                    Ok(None)
                }
                Err(e) => Err(e),
            }
        } else {
            println!("Warning: DG_ScreenBuffer pointer not found in memory");
            Ok(None)
        }
    }
}

pub fn run_egglog_and_save_image(
    egglog_file: &str,
    output_image: &str,
) -> Result<(), Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    // DOOM resolution: 640x400 = 256,000 pixels
    let framebuffer = Arc::new(Mutex::new(vec![0u32; 640 * 400]));

    let draw_cmd = DrawCommand {
        framebuffer: framebuffer.clone(),
    };
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;

    println!("Running egglog program...");
    egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;
    println!("Ran egglog program successfully");

    // Create image from framebuffer
    let fb = framebuffer.lock().unwrap();
    let non_zero = fb.iter().filter(|&&x| x != 0).count();
    println!("Framebuffer has {} non-zero pixels", non_zero);

    let mut img: ImageBuffer<Rgba<u8>, Vec<u8>> = ImageBuffer::new(640, 400);

    for (i, &pixel_value) in fb.iter().enumerate().take(640 * 400) {
        let x = (i % 640) as u32;
        let y = (i / 640) as u32;

        let r = ((pixel_value >> 16) & 0xFF) as u8;
        let g = ((pixel_value >> 8) & 0xFF) as u8;
        let b = (pixel_value & 0xFF) as u8;
        let a = 255u8;

        img.put_pixel(x, y, Rgba([r, g, b, a]));
    }

    println!("Saving image to: {}", output_image);
    img.save(output_image)?;
    println!("Image saved successfully!");

    Ok(())
}

pub fn run_egglog_with_stats(egglog_file: &str) -> Result<(), Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; 640 * 400]));

    let draw_cmd = DrawCommand {
        framebuffer: framebuffer.clone(),
    };
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;

    println!("Running egglog program...");
    let start = std::time::Instant::now();
    egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;
    let elapsed = start.elapsed();

    println!("Ran egglog program successfully in {:?}", elapsed);

    // Print some stats
    let fb = framebuffer.lock().unwrap();
    let non_zero = fb.iter().filter(|&&x| x != 0).count();
    println!(
        "Framebuffer has {} non-zero pixels out of {}",
        non_zero,
        640 * 400
    );

    Ok(())
}
