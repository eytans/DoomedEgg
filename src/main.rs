use egglog::{
    ast::{Expr, Literal},
    CommandOutput, EGraph, Error, UserDefinedCommand,
};
use iced::{
    executor, widget::canvas, window, Application, Command, Element, Length, Point, Rectangle,
    Renderer, Size, Theme,
};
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
        // We need to:
        // 1. Read the pointer value from address 0x810a23d0
        // 2. Read the framebuffer data starting at that pointer address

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

// Define the Iced Application
struct FrameWindow {
    framebuffer: Arc<Mutex<Vec<u32>>>,
}

impl Application for FrameWindow {
    type Executor = executor::Default;
    type Message = ();
    type Theme = Theme;
    type Flags = Arc<Mutex<Vec<u32>>>;

    fn new(flags: Self::Flags) -> (Self, Command<()>) {
        (FrameWindow { framebuffer: flags }, Command::none())
    }

    fn title(&self) -> String {
        String::from("Egglog Frame Viewer")
    }

    fn update(&mut self, _message: ()) -> Command<()> {
        Command::none()
    }

    fn view(&self) -> Element<'_, ()> {
        canvas::Canvas::new(FrameProgram {
            framebuffer: self.framebuffer.clone(),
        })
        .width(Length::Fill)
        .height(Length::Fill)
        .into()
    }
}

struct FrameProgram {
    framebuffer: Arc<Mutex<Vec<u32>>>,
}

impl canvas::Program<()> for FrameProgram {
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

        // DOOM resolution: 640x400
        const WIDTH: usize = 640;
        const HEIGHT: usize = 400;
        let pixel_width = bounds.width / WIDTH as f32;
        let pixel_height = bounds.height / HEIGHT as f32;

        let framebuffer = self.framebuffer.lock().unwrap();

        for (i, &pixel_value) in framebuffer.iter().enumerate().take(WIDTH * HEIGHT) {
            let x = (i % WIDTH) as f32;
            let y = (i / WIDTH) as f32;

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

fn load_framebuffer_from_egglog(
    egglog_file: &str,
) -> Result<Arc<Mutex<Vec<u32>>>, Box<dyn std::error::Error>> {
    println!("Loading egglog file: {}", egglog_file);

    let mut egraph = EGraph::default();
    // DOOM resolution: 640x400 = 256,000 pixels
    let framebuffer = Arc::new(Mutex::new(vec![0u32; 640 * 400]));

    let draw_cmd = DrawCommand {
        framebuffer: framebuffer.clone(),
    };
    egraph.add_command("draw".to_string(), Arc::new(draw_cmd))?;

    let program_text = fs::read_to_string(egglog_file)?;
    egraph.parse_and_run_program(Some(egglog_file.to_string()), &program_text)?;

    println!("Ran egglog program successfully");

    {
        let fb = framebuffer.lock().unwrap();
        let non_zero = fb.iter().filter(|&&x| x != 0).count();
        println!("Framebuffer has {} non-zero pixels", non_zero);
    }

    Ok(framebuffer)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let framebuffer = load_framebuffer_from_egglog("framebuffer_test.egg")?;

    let settings = iced::Settings {
        window: iced::window::Settings {
            size: Size::new(640.0, 400.0), // DOOM resolution
            resizable: true,
            ..Default::default()
        },
        flags: framebuffer.clone(),
        ..Default::default()
    };

    FrameWindow::run(settings)?;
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
