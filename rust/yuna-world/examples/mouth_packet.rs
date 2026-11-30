fn main() -> Result<(), Box<dyn std::error::Error>> {
    let level: f64 = std::env::args()
        .nth(1)
        .ok_or("missing amplitude")?
        .parse()?;
    println!("{}", yuna_world::warudo::mouth_packet(level)?);
    Ok(())
}
