#[cfg(all(windows, feature = "wasapi"))]
fn main() {
    let (input, output) = yuna_voice::wasapi::default_audio_formats();
    println!("Default input: {input:?}");
    println!("Default output: {output:?}");
}

#[cfg(not(all(windows, feature = "wasapi")))]
fn main() {
    eprintln!("The audio device probe requires Windows and --features wasapi");
    std::process::exit(2);
}
