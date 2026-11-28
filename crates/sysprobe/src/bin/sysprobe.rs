//! `sysprobe [--matching] [--pretty]` — prints the scan result as JSON.

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "-h" || a == "--help") {
        println!("usage: sysprobe [--matching] [--pretty]\n  --matching  print only the minimal profile sent to the backend\n  --pretty    pretty-print JSON");
        return;
    }
    let profile = sysprobe::scan();
    let pretty = args.iter().any(|a| a == "--pretty");
    let value = if args.iter().any(|a| a == "--matching") {
        serde_json::to_value(sysprobe::to_matching_profile(&profile))
    } else {
        serde_json::to_value(&profile)
    }
    .expect("profile serialises");
    let out = if pretty { serde_json::to_string_pretty(&value) } else { serde_json::to_string(&value) };
    println!("{}", out.expect("json"));
}
