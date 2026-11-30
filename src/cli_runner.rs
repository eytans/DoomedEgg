use crate::{framebuffer_to_rgba_bytes, DrawCommand, SCREEN_HEIGHT, SCREEN_PIXELS, SCREEN_WIDTH};
use egglog::EGraph;
use image::{ImageBuffer, Rgba};
use std::fs;
use std::sync::{Arc, Mutex};

pub fn run_egglog_and_save_image(
    egglog_file: &str,
    output_image: &str,
) -> Result<(), Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));

    let draw_cmd = DrawCommand::new(framebuffer.clone());
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;

    println!("Running egglog program...");
    let outputs = egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;
    for out in outputs {
        println!("{}", out);
    }
    println!("Ran egglog program successfully");

    let fb = framebuffer.lock().unwrap();
    let non_zero = fb.iter().filter(|&&x| x != 0).count();
    println!("Framebuffer has {} non-zero pixels", non_zero);

    let rgba = framebuffer_to_rgba_bytes(&fb);
    let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
        ImageBuffer::from_raw(SCREEN_WIDTH as u32, SCREEN_HEIGHT as u32, rgba)
            .expect("framebuffer dimensions match RGBA buffer length");

    println!("Saving image to: {}", output_image);
    img.save(output_image)?;
    println!("Image saved successfully!");

    Ok(())
}

pub fn run_egglog_with_stats(egglog_file: &str) -> Result<(), Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    let framebuffer = Arc::new(Mutex::new(vec![0u32; SCREEN_PIXELS]));

    let draw_cmd = DrawCommand::new(framebuffer.clone());
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;

    println!("Running egglog program...");
    let start = std::time::Instant::now();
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

    Ok(())
}
