use anyhow::{bail, ensure, Context, Result};
use std::{
    env, fs,
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::{
        fs::PermissionsExt,
        net::{UnixListener, UnixStream},
    },
    path::Path,
    time::{Duration, Instant},
};
use transcend::{Program, Request};

const LIMIT: usize = 512 * 1024;
fn answer(program: &Program, line: &[u8]) -> Result<Vec<u8>> {
    let request = serde_json::from_slice(line)?;
    let result = serde_json::to_vec(&program.run(&request)?)?;
    ensure!(result.len() < LIMIT, "reply limit");
    Ok(result)
}
fn read<R: BufRead>(r: &mut R) -> Result<Vec<u8>> {
    let mut line = Vec::new();
    r.take((LIMIT + 1) as u64).read_until(b'\n', &mut line)?;
    ensure!(line.len() <= LIMIT, "request limit");
    Ok(line)
}
fn handle(program: &Program, mut stream: UnixStream) -> Result<()> {
    let timeout = Some(Duration::from_millis(250));
    stream.set_read_timeout(timeout)?;
    stream.set_write_timeout(timeout)?;
    let line = read(&mut BufReader::new(&stream))?;
    let result = answer(program, &line).unwrap_or_else(|_| br#"{"error":"rejected"}"#.to_vec());
    stream.write_all(&result)?;
    stream.write_all(b"\n")?;
    Ok(())
}
fn serve(program: Program, path: &Path) -> Result<()> {
    let dir = path.parent().context("missing socket directory")?;
    ensure!(
        fs::metadata(dir)?.permissions().mode() & 0o077 == 0,
        "socket directory must be private (0700)"
    );
    let socket = UnixListener::bind(path)?;
    fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;
    eprintln!("serving {}", program.digest);
    let p = &program;
    std::thread::scope(|scope| {
        for _ in 0..4 {
            let s = &socket;
            scope.spawn(move || {
                for stream in s.incoming() {
                    match stream {
                        Ok(stream) => {
                            let _ = handle(p, stream);
                        }
                        Err(_) => std::thread::sleep(Duration::from_millis(50)),
                    }
                }
            });
        }
    });
    Ok(())
}
fn main() -> Result<()> {
    let argv: Vec<_> = env::args().skip(1).collect();
    ensure!(
        argv.len() >= 2,
        "transcend check|run|bench|serve|invoke|dispatch PROGRAM [SOCKET]"
    );
    if argv[0] == "dispatch" {
        let app = transcend::module::application::Application::load(&fs::read(&argv[1])?)?;
        let mut input = io::stdin().lock();
        let mut output = io::stdout().lock();
        loop {
            let frame = read(&mut input)?;
            if frame.is_empty() {
                return Ok(());
            }
            let result = app.dispatch(&frame).unwrap_or_else(
                |e| serde_json::json!({"status":"rejected","reason":e.to_string()}),
            );
            writeln!(output, "{}", result)?;
            output.flush()?;
        }
    }
    if argv[0] == "invoke" {
        let module = transcend::module::Module::load(&fs::read(&argv[1])?)?;
        let mut input = io::stdin().lock();
        loop {
            let frame = read(&mut input)?;
            if frame.is_empty() {
                return Ok(());
            }
            let result = module.invoke(&frame).unwrap_or_else(
                |e| serde_json::json!({"status":"rejected","reason":e.to_string()}),
            );
            writeln!(io::stdout().lock(), "{}", result)?;
        }
    }
    let program = Program::load(&fs::read(&argv[1])?)?;
    let mut stdin = io::stdin().lock();
    match argv[0].as_str() {
        "check" => println!("{}", program.digest),
        "serve" => serve(
            program,
            Path::new(argv.get(2).context("socket path required")?),
        )?,
        "run" => loop {
            let line = read(&mut stdin)?;
            if line.is_empty() {
                break;
            }
            let mut out = io::stdout().lock();
            out.write_all(&answer(&program, &line)?)?;
            out.write_all(b"\n")?;
        },
        "bench" => {
            let input: Request = serde_json::from_slice(&read(&mut stdin)?)?;
            let mut ns = Vec::new();
            for i in 0..10100 {
                let start = Instant::now();
                std::hint::black_box(program.run(std::hint::black_box(&input))?);
                if i >= 100 {
                    ns.push(start.elapsed().as_nanos())
                }
            }
            ns.sort_unstable();
            println!(
                "{}",
                serde_json::json!({"unit":"ns","scope":"decisions only","n":ns.len(),"p50":ns[4999],"p95":ns[9499],"p99":ns[9899]})
            );
        }
        _ => bail!("unknown command"),
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::net::UnixStream;

    #[test]
    fn private_channel_rejects_bad_frames_and_answers_the_right_revision() {
        let prog=Program::load(br#"{"schema":"transcend.plan/1","tenant":"test","currency":"EUR","policy":"review","rules":[{"id":"test","owner":"sample","when":[["count","gt",3]],"emit":{"op":"reject","message":"limit"}}]}"#).unwrap();
        for (frame, valid) in [
            (
                r#"{"tenant":"test","revision":"rev1","currency":"EUR","items":[]}"#,
                true,
            ),
            ("{}", false),
        ] {
            let (mut client, server) = UnixStream::pair().unwrap();
            writeln!(client, "{frame}").unwrap();
            handle(&prog, server).unwrap();
            let reply: serde_json::Value =
                serde_json::from_slice(&read(&mut BufReader::new(client)).unwrap()).unwrap();
            if valid {
                assert_eq!(reply["revision"], "rev1");
                assert_eq!(reply["plan"], prog.digest);
            } else {
                assert_eq!(reply["error"], "rejected");
            }
        }
        assert!(read(&mut &vec![0u8; LIMIT + 1][..]).is_err());
    }
}
