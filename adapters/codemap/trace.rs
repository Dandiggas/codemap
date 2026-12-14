// Local recorder for scalar fields. Use a fresh request ID on each invocation.
use std::{env, fs::OpenOptions, io::Write, time::Instant};

fn quote(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars().take(256) {
        match c {
            '"' | '\\' => {
                out.push('\\');
                out.push(c);
            }
            c if c.is_control() => out.push(' '),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

pub fn start(
    request: &str,
    span: &str,
    parent: &str,
    file: &str,
    name: &str,
    input: &[(&str, &str)],
) -> impl FnOnce(&str) {
    let target = env::var("CODEMAP_TRACE_FILE").ok();
    let fields = env::var("CODEMAP_FIELDS").unwrap_or_default();
    let visible = |key: &str| fields.split(',').any(|f| f == key);
    let prefix = format!("\"request\":{},\"span\":{}", quote(request), quote(span));
    let send = move |event: String| {
        if let Some(path) = &target {
            let line = format!("{{{prefix},{event}}}\n");
            if line.len() <= 16384 {
                if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
                    let _ = f.write_all(line.as_bytes());
                }
            }
        }
    };
    let values = input
        .iter()
        .filter(|(k, _)| visible(k))
        .map(|(k, v)| format!("{}:{}", quote(k), quote(v)))
        .collect::<Vec<_>>()
        .join(",");
    send(format!(
        "\"parent\":{},\"file\":{},\"name\":{},\"input\":{{{}}}",
        quote(parent),
        quote(file),
        quote(name),
        values
    ));
    let show = visible("return");
    let start = Instant::now();
    move |result| {
        let value = if !show {
            "null".to_owned()
        } else if matches!(result, "true" | "false" | "null")
            || result.parse::<i64>().is_ok_and(|v| v.to_string() == result)
        {
            result.to_owned()
        } else {
            quote(result)
        };
        send(format!(
            "\"ms\":{},\"result\":{}",
            start.elapsed().as_secs_f64() * 1000.,
            value
        ));
    }
}
