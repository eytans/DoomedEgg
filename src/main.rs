use iced::{
    executor,
    widget::{canvas, Column},
    Application, Command, Element, Length, Point, Rectangle, Theme, Size, Renderer, window,
    keyboard::{self, key::Named as NamedKey},
};
use std::sync::{Arc, Mutex};
use egglog::EGraph;
use std::fs;

// 1. Define the Command Struct
struct DrawFrameAndGetKey;

// 2. Define the Iced Application
struct FrameWindow {
    result_store: Arc<Mutex<Option<i64>>>,
    framebuffer: Arc<Vec<u32>>,  // Shared framebuffer data (RGB values)
}

#[derive(Debug, Clone)]
enum Message {
    KeyPressed(iced::keyboard::Key),
}

impl Application for FrameWindow {
    type Executor = executor::Default;
    type Message = Message;
    type Theme = Theme;
    type Flags = (Arc<Mutex<Option<i64>>>, Arc<Vec<u32>>);

    fn new(flags: Self::Flags) -> (Self, Command<Message>) {
        (FrameWindow {
            result_store: flags.0,
            framebuffer: flags.1,
        }, Command::none())
    }

    fn title(&self) -> String {
        String::from("Egglog Frame Viewer")
    }

    fn update(&mut self, message: Message) -> Command<Message> {
        match message {
            Message::KeyPressed(key) => {
                // Map a few keys to i64 values for demonstration
                let val = match key {
                    keyboard::Key::Character(ref s) => match s.as_str() {
                        "1" => 1,
                        "2" => 2,
                        _ => 0,
                    },
                    keyboard::Key::Named(NamedKey::Enter) => 100,
                    _ => 0,
                };

                // Store result
                *self.result_store.lock().unwrap() = Some(val);

                // For demo, just print and close window
                println!("Key pressed: {}", val);
                window::close(window::Id::MAIN)
            }
        }
    }

    fn view(&self) -> Element<Message> {
        // Draw the "Frame" using a Canvas
        let frame_display = canvas::Canvas::new(FrameProgram {
            framebuffer: self.framebuffer.clone(),
        })
            .width(Length::Fill)
            .height(Length::Fill);

        Column::new()
            .push(frame_display)
            .into()
    }
}

// 3. Define the Canvas Program to draw pixels
struct FrameProgram {
    framebuffer: Arc<Vec<u32>>,
}

impl canvas::Program<Message> for FrameProgram {
    type State = ();

    fn draw(
        &self,
        _state: &Self::State,
        renderer: &Renderer,
        _theme: &Theme,
        bounds: Rectangle,
        _cursor: iced::mouse::Cursor,
    ) -> Vec<canvas::Geometry> {
        let mut frame = canvas::Frame::new(renderer, bounds.size());

        // Render framebuffer as a grid
        // Assume a 100x50 grid (5000 pixels) for now
        const WIDTH: usize = 100;
        const HEIGHT: usize = 50;
        let pixel_width = bounds.width / WIDTH as f32;
        let pixel_height = bounds.height / HEIGHT as f32;

        for (i, &pixel_value) in self.framebuffer.iter().enumerate().take(WIDTH * HEIGHT) {
            let x = (i % WIDTH) as f32;
            let y = (i / WIDTH) as f32;

            // Convert pixel value to color
            // Assuming RGBA format in memory (or just intensity)
            let r = ((pixel_value >> 16) & 0xFF) as f32 / 255.0;
            let g = ((pixel_value >> 8) & 0xFF) as f32 / 255.0;
            let b = (pixel_value & 0xFF) as f32 / 255.0;

            frame.fill_rectangle(
                Point::new(x * pixel_width, y * pixel_height),
                Size::new(pixel_width, pixel_height),
                iced::Color::from_rgb(r, g, b),
            );
        }

        vec![frame.into_geometry()]
    }
}

// Function to load egglog program and extract memory values
fn load_framebuffer_from_egglog(egglog_file: &str) -> Result<Vec<u32>, Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    // Create EGraph
    let mut egraph = EGraph::default();

    // Read the egglog file
    let program_text = fs::read_to_string(egglog_file)?;

    // Parse and run the program
    egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;

    println!("Ran egglog program successfully");

    // Extract memory values by printing the entire mem function
    // This is much faster than extracting individual addresses
    let print_cmd = "(print mem)";
    let outputs = egraph.parse_and_run_program(None, print_cmd)?;

    println!("Got memory function output");

    // Parse the output to extract address-value pairs
    // The output format is typically: (mem addr) -> value
    let mut memory_map = std::collections::HashMap::new();

    if !outputs.is_empty() {
        let output_str = outputs[0].to_string();
        println!("Memory output:\n{}", output_str);

        // Parse the output line by line
        for line in output_str.lines() {
            // Look for lines like "(mem 100) -> 16711680"
            if let Some((addr_part, value_part)) = line.split_once("->") {
                // Extract address from "(mem 100)"
                if let Some(addr_str) = addr_part.trim().strip_prefix("(mem ").and_then(|s| s.strip_suffix(")")) {
                    if let Ok(addr) = addr_str.trim().parse::<usize>() {
                        if let Ok(value) = value_part.trim().parse::<i64>() {
                            memory_map.insert(addr, value as u32);
                        }
                    }
                }
            }
        }
    }

    println!("Parsed {} memory entries", memory_map.len());

    // Build framebuffer array with values from 1-5000
    let mut framebuffer = Vec::new();
    for addr in 1..=5000 {
        let value = memory_map.get(&addr).copied().unwrap_or(0);
        framebuffer.push(value);
    }

    println!("Built framebuffer with {} values", framebuffer.len());

    Ok(framebuffer)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Load framebuffer from egglog
    let framebuffer = load_framebuffer_from_egglog("framebuffer_test.egg")?;
    let framebuffer = Arc::new(framebuffer);

    let result_store = Arc::new(Mutex::new(None));

    let settings = iced::Settings {
        window: iced::window::Settings {
            size: Size::new(480.0, 640.0),
            resizable: false,
            ..Default::default()
        },
        flags: (result_store.clone(), framebuffer.clone()),
        ..Default::default()
    };

    FrameWindow::run(settings)?;

    let final_value = *result_store.lock().unwrap();
    println!("Final value: {:?}", final_value);

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_draw_frame_struct() {
        let _cmd = DrawFrameAndGetKey;
        // Placeholder test
        assert!(true);
    }
}