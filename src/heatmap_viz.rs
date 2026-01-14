//! Generic Heatmap Visualization for Egglog Functions
//! 
//! This module provides a reusable heatmap visualizer that can display
//! any egglog function as a 2D image. Useful for:
//! - Memory state visualization (address -> value)
//! - Cost function debugging
//! - Any function where patterns in 2D are meaningful

use egglog::{ast::Expr, CommandOutput, EGraph, Error, UserDefinedCommand};
use std::sync::{Arc, Mutex};

/// Configuration for the heatmap
pub struct HeatmapConfig {
    /// Width of the heatmap in pixels
    pub width: usize,
    /// Height of the heatmap in pixels  
    pub height: usize,
    /// Function to map input key to x coordinate
    pub key_to_x: Box<dyn Fn(i64) -> usize + Send + Sync>,
    /// Function to map input key to y coordinate
    pub key_to_y: Box<dyn Fn(i64) -> usize + Send + Sync>,
    /// Function to map value to color (ARGB u32)
    pub value_to_color: Box<dyn Fn(i64) -> u32 + Send + Sync>,
}

impl Default for HeatmapConfig {
    fn default() -> Self {
        HeatmapConfig {
            width: 256,
            height: 256,
            // Default: treat key as linear address, wrap into 2D
            key_to_x: Box::new(|k| (k as usize) % 256),
            key_to_y: Box::new(|k| ((k as usize) / 256) % 256),
            // Default: grayscale based on value
            value_to_color: Box::new(|v| {
                let intensity = ((v & 0xFF) as u8) as u32;
                0xFF000000 | (intensity << 16) | (intensity << 8) | intensity
            }),
        }
    }
}

/// A heatmap visualization command
pub struct HeatmapViz {
    pub config: HeatmapConfig,
    pub pixels: Arc<Mutex<Vec<u32>>>,
}

impl HeatmapViz {
    pub fn new(config: HeatmapConfig) -> Self {
        let size = config.width * config.height;
        HeatmapViz {
            pixels: Arc::new(Mutex::new(vec![0xFF000000; size])), // Black background
            config,
        }
    }

    pub fn get_pixels(&self) -> Arc<Mutex<Vec<u32>>> {
        self.pixels.clone()
    }
}

impl UserDefinedCommand for HeatmapViz {
    fn update(&self, egraph: &mut EGraph, args: &[Expr]) -> Result<Option<CommandOutput>, Error> {
        // First argument: function name to visualize
        let func_name = match args.get(0) {
            Some(Expr::Lit(_, egglog::ast::Literal::String(s))) => s.to_string(),
            _ => return Err(Error::BackendError("Expected function name as string".into())),
        };

        let mut pixels = self.pixels.lock().unwrap();
        
        // Clear to black
        pixels.fill(0xFF000000);

        let width = self.config.width;
        let height = self.config.height;

        // Iterate over all rows in the function
        egraph.for_each_row(&func_name, |vals| {
            if vals.len() >= 2 {
                let key = egraph.eval_i64(vals[0]);
                let value = egraph.eval_i64(vals[1]);

                let x = (self.config.key_to_x)(key);
                let y = (self.config.key_to_y)(key);

                if x < width && y < height {
                    let idx = y * width + x;
                    if idx < pixels.len() {
                        pixels[idx] = (self.config.value_to_color)(value);
                    }
                }
            }
        })?;

        let non_black = pixels.iter().filter(|&&p| p != 0xFF000000).count();
        Ok(Some(CommandOutput::String(format!(
            "Heatmap updated: {} non-background pixels", non_black
        ))))
    }
}

// Preset configurations for common use cases

impl HeatmapConfig {
    /// Memory visualization: address space as 2D grid
    pub fn memory(base_addr: i64, width: usize, height: usize) -> Self {
        HeatmapConfig {
            width,
            height,
            key_to_x: Box::new(move |addr| ((addr - base_addr) as usize) % width),
            key_to_y: Box::new(move |addr| (((addr - base_addr) as usize) / width) % height),
            value_to_color: Box::new(|v| {
                // Color based on byte value - could be more sophisticated
                let r = ((v >> 16) & 0xFF) as u32;
                let g = ((v >> 8) & 0xFF) as u32;
                let b = (v & 0xFF) as u32;
                0xFF000000 | (r << 16) | (g << 8) | b
            }),
        }
    }

    /// Activity heatmap: show which addresses were accessed
    pub fn activity(base_addr: i64, width: usize, height: usize) -> Self {
        HeatmapConfig {
            width,
            height,
            key_to_x: Box::new(move |addr| ((addr - base_addr) as usize) % width),
            key_to_y: Box::new(move |addr| (((addr - base_addr) as usize) / width) % height),
            // Red = hot (accessed)
            value_to_color: Box::new(|_| 0xFFFF0000),
        }
    }

    /// Signed value heatmap: blue=negative, green=zero, red=positive
    pub fn signed_value(width: usize, height: usize) -> Self {
        HeatmapConfig {
            width,
            height,
            key_to_x: Box::new(move |k| (k as usize) % width),
            key_to_y: Box::new(move |k| ((k as usize) / width) % height),
            value_to_color: Box::new(|v| {
                if v == 0 {
                    0xFF00FF00 // Green for zero
                } else if v < 0 {
                    let intensity = ((-v).min(255)) as u32;
                    0xFF000000 | intensity // Blue for negative
                } else {
                    let intensity = (v.min(255)) as u32;
                    0xFF000000 | (intensity << 16) // Red for positive
                }
            }),
        }
    }
}
