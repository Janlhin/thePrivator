//! Reusable sidecar worker processes.
//!
//! Every Tauri command used to spawn a fresh sidecar, write one NDJSON line,
//! close stdin, and wait for the process to exit. That is simple and it isolates
//! failures, but it pays a full PyInstaller `--onefile` self-extraction per
//! command, and it reads the child's pipes only *after* it exits -- so any
//! command whose output outgrows the pipe buffer deadlocks and surfaces as a
//! timeout.
//!
//! This module keeps the workers alive between commands instead.
//!
//! It is a pool rather than a single daemon on purpose. The Python side loops
//! `for raw_line in stdin`, strictly serially, so one shared process would make
//! a two-minute identity audit block the twelve-second status poll behind it --
//! worse than what it replaces. A pool keeps each worker serial, which is what
//! the Python loop already guarantees, while different commands still run
//! concurrently on different workers.
//!
//! That serial-per-worker property is also what makes stderr attribution exact:
//! the sidecar flushes a request's diagnostics before its response, so once the
//! response line arrives, everything waiting on that worker's stderr belongs to
//! that request and nothing later can have been interleaved.

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdin, Command as StdCommand, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Condvar, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};
use crate::diagnostics::DiagnosticStore;
use crate::sidecar::{SidecarProcessOutput, SidecarRunnerError};

/// Idle workers kept warm. Beyond this they are dropped rather than pooled, so a
/// burst of parallel commands does not leave a pile of processes behind.
const MAX_IDLE_WORKERS: usize = 4;

/// Hard ceiling on in-flight workers, including ones not yet returned to the
/// idle pool. Prevents a burst of parallel commands from spawning unbounded
/// onefile PyInstaller processes.
const MAX_ACTIVE_WORKERS: usize = 8;

const CANCEL_POLL_INTERVAL: Duration = Duration::from_millis(50);

/// Grace period for a worker to exit after its stdin closes, before it is killed.
const WORKER_SHUTDOWN_GRACE: Duration = Duration::from_millis(250);

/// How long to keep collecting stderr after a response arrives.
///
/// The sidecar flushes a request's diagnostics before its response, but the two
/// pipes are read by separate threads, so write order does not guarantee delivery
/// order. This window covers the gap. Anything still late is carried into the
/// next exchange rather than dropped -- each diagnostic line identifies its own
/// request, so which round-trip carried it does not change where it is recorded.
const STDERR_SETTLE_WINDOW: Duration = Duration::from_millis(50);

/// Windows job object that terminates the whole PyInstaller `--onefile` tree
/// when its handle is closed. Rust's `Child::kill` only terminates the
/// bootloader parent, leaving the Python grandchild holding its socket.
#[cfg(windows)]
pub(crate) mod windows_job {
    use std::ffi::c_void;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;
    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: u32 = 9;

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        scheduling_class: u32,
        priority_class: u32,
        affinity: usize,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *const c_void, lp_name: *const u16) -> *mut c_void;
        fn SetInformationJobObject(
            h_job: *mut c_void,
            job_object_information_class: u32,
            lp_job_object_information: *const c_void,
            cb_job_object_information_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: *mut c_void, h_process: *mut c_void) -> i32;
        fn CloseHandle(h_object: *mut c_void) -> i32;
    }

    pub(crate) struct JobGuard {
        handle: *mut c_void,
    }

    // SAFETY: the job handle is owned exclusively by this guard and Windows
    // permits CloseHandle from any thread; it is never shared without the guard.
    unsafe impl Send for JobGuard {}
    unsafe impl Sync for JobGuard {}

    impl JobGuard {
        pub(crate) fn assign(child: &Child) -> Option<Self> {
            unsafe {
                let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if handle.is_null() {
                    return None;
                }
                let guard = Self { handle };
                let mut info: JobObjectExtendedLimitInformation = std::mem::zeroed();
                info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let set = SetInformationJobObject(
                    handle,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    &info as *const _ as *const c_void,
                    std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
                );
                if set == 0 {
                    return None;
                }
                let assigned = AssignProcessToJobObject(
                    handle,
                    child.as_raw_handle() as *mut c_void,
                );
                if assigned == 0 {
                    return None;
                }
                Some(guard)
            }
        }
    }

    impl Drop for JobGuard {
        fn drop(&mut self) {
            unsafe {
                let _ = CloseHandle(self.handle);
            }
        }
    }
}

/// Bounds the number of simultaneously running sidecar workers.
struct ActiveSlots {
    in_flight: Mutex<usize>,
    available: Condvar,
}

impl ActiveSlots {
    fn new() -> Self {
        Self {
            in_flight: Mutex::new(0),
            available: Condvar::new(),
        }
    }

    fn acquire(&self, timeout: Duration) -> Result<ActiveSlotGuard<'_>, SidecarRunnerError> {
        let deadline = Instant::now() + timeout;
        let mut count = self.in_flight.lock().unwrap_or_else(|e| e.into_inner());
        while *count >= MAX_ACTIVE_WORKERS {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(SidecarRunnerError::Timeout);
            }
            let (next, wait) = self
                .available
                .wait_timeout(count, remaining)
                .unwrap_or_else(|e| e.into_inner());
            count = next;
            if wait.timed_out() && *count >= MAX_ACTIVE_WORKERS {
                return Err(SidecarRunnerError::Timeout);
            }
        }
        *count += 1;
        Ok(ActiveSlotGuard(self))
    }
}

struct ActiveSlotGuard<'a>(&'a ActiveSlots);

impl Drop for ActiveSlotGuard<'_> {
    fn drop(&mut self) {
        let mut count = self.0.in_flight.lock().unwrap_or_else(|e| e.into_inner());
        *count = count.saturating_sub(1);
        self.0.available.notify_one();
    }
}

/// One live sidecar process holding an open NDJSON conversation.
struct Worker {
    child: Child,
    stdin: ChildStdin,
    stdout_rx: Receiver<String>,
    stderr_rx: Receiver<String>,
    stdout_thread: JoinHandle<()>,
    stderr_thread: JoinHandle<()>,
    /// Diagnostics that arrived too late for their own exchange.
    pending_stderr: String,
    /// On Windows, owns the job that kills the bootloader's Python child.
    #[cfg(windows)]
    job: Option<windows_job::JobGuard>,
}

impl Worker {
    fn spawn(mut command: StdCommand) -> Result<Self, SidecarRunnerError> {
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            // A onefile launcher has a Python child. Isolate both so timeout
            // cleanup cannot leave the child behind or signal the desktop app.
            command.process_group(0);
        }
        // Force UTF-8 on the Python side so NDJSON diagnostics never encode as
        // cp936/GBK under a non-UTF-8 Windows locale.
        command
            .env("PYTHONIOENCODING", "utf-8")
            .env("PYTHONUTF8", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        let mut child = command
            .spawn()
            .map_err(|_| SidecarRunnerError::Unavailable)?;
        #[cfg(windows)]
        let job = windows_job::JobGuard::assign(&child);

        // Every failure path after spawn must reap the child, otherwise a
        // missing pipe handle leaks a live process.
        let (stdin, stdout, stderr) = match (child.stdin.take(), child.stdout.take(), child.stderr.take()) {
            (Some(stdin), Some(stdout), Some(stderr)) => (stdin, stdout, stderr),
            _ => {
                kill_and_wait(&mut child);
                return Err(SidecarRunnerError::Io);
            }
        };

        // Both pipes are drained continuously by their own thread. Reading them
        // only on demand is what made the previous implementation deadlock once
        // a response outgrew the pipe buffer.
        let (stdout_rx, stdout_thread) = spawn_line_reader(stdout);
        let (stderr_rx, stderr_thread) = spawn_line_reader(stderr);

        Ok(Self {
            child,
            stdin,
            stdout_rx,
            stderr_rx,
            stdout_thread,
            stderr_thread,
            pending_stderr: String::new(),
            #[cfg(windows)]
            job,
        })
    }

    /// Send one request and wait for its response line.
    ///
    /// Returns `Err` if the worker is unusable afterwards; the caller must not
    /// return it to the pool in that case.
    fn exchange(
        &mut self,
        request_line: &str,
        timeout: Duration,
        cancel: &AtomicBool,
    ) -> Result<SidecarProcessOutput, SidecarRunnerError> {
        // Carry forward anything an earlier exchange did not manage to collect.
        // Dropping it would silently lose diagnostics; each line names its own
        // request, so reporting it here records it under the right id regardless.
        let mut stderr = self.drain_stderr();

        // A stray stdout line would mean a previous response went unread, which
        // makes every later reply answer the wrong caller. Refuse to continue.
        if self.stdout_rx.try_recv().is_ok() {
            return Err(SidecarRunnerError::Io);
        }

        self.stdin
            .write_all(request_line.as_bytes())
            .and_then(|()| self.stdin.write_all(b"\n"))
            .and_then(|()| self.stdin.flush())
            .map_err(|_| SidecarRunnerError::Io)?;

        let deadline = Instant::now() + timeout;
        let stdout = loop {
            if cancel.load(Ordering::SeqCst) {
                return Err(SidecarRunnerError::Cancelled);
            }
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(SidecarRunnerError::Timeout);
            }
            match self.stdout_rx.recv_timeout(remaining.min(CANCEL_POLL_INTERVAL)) {
                Ok(line) => break line,
                Err(RecvTimeoutError::Timeout) => continue,
                // The reader thread ended, which means the pipe closed: the worker died.
                Err(RecvTimeoutError::Disconnected) => return Err(SidecarRunnerError::Io),
            }
        };

        stderr.push_str(&drain_settling(&self.stderr_rx, STDERR_SETTLE_WINDOW));

        Ok(SidecarProcessOutput {
            // A pooled worker does not exit per request. Reaching this point means
            // the exchange completed, which is what the caller's exit-code check
            // was standing in for.
            exit_code: Some(0),
            stdout,
            stderr,
        })
    }

    /// Collect all stderr currently queued, including late diagnostics.
    fn drain_stderr(&mut self) -> String {
        let mut out = std::mem::take(&mut self.pending_stderr);
        out.push_str(&drain_pending(&self.stderr_rx));
        out
    }

    /// Whether the process is still running and can take another request.
    fn is_healthy(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }

    /// Stash whatever arrived after the last exchange finished collecting.
    fn absorb_late_stderr(&mut self) {
        let late = drain_pending(&self.stderr_rx);
        self.pending_stderr.push_str(&late);
    }

    fn shutdown(mut self) -> String {
        // Diagnostics that arrived during the settle window or after the last
        // exchange must survive worker shutdown instead of being discarded.
        let mut late = std::mem::take(&mut self.pending_stderr);
        late.push_str(&drain_pending(&self.stderr_rx));
        // Closing stdin is the documented way to end the NDJSON loop; killing is
        // the fallback for a worker that is wedged.
        drop(self.stdin);
        let deadline = Instant::now() + WORKER_SHUTDOWN_GRACE;
        let mut exited = false;
        loop {
            match self.child.try_wait() {
                Ok(Some(_)) => {
                    exited = true;
                    break;
                }
                Ok(None) if Instant::now() >= deadline => break,
                Ok(None) => thread::sleep(Duration::from_millis(10)),
                Err(_) => break,
            }
        }
        if !exited && matches!(self.child.try_wait(), Ok(None)) {
            #[cfg(unix)]
            unsafe {
                // SAFETY: the group id was created in `spawn` with this child's
                // PID, and try_wait just confirmed it has not been reaped, so the
                // id still names this worker's group rather than a recycled one.
                libc::kill(-(self.child.id() as i32), libc::SIGKILL);
            }
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
        // Closing the job handle kills any surviving Python grandchild on
        // Windows before reader threads are joined.
        #[cfg(windows)]
        drop(self.job.take());
        // Readers exit on EOF once the pipes close; join bounded so a grandchild
        // that inherited a pipe cannot hold the shutdown open forever.
        join_bounded(self.stdout_thread, WORKER_SHUTDOWN_GRACE);
        join_bounded(self.stderr_thread, WORKER_SHUTDOWN_GRACE);
        late.push_str(&drain_pending(&self.stderr_rx));
        late
    }
}

fn kill_and_wait(child: &mut Child) {
    if !matches!(child.try_wait(), Ok(Some(_))) {
        #[cfg(unix)]
        unsafe {
            // The child was spawned in its own process group and has not been
            // reaped, so -pid still names that group.
            libc::kill(-(child.id() as i32), libc::SIGKILL);
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Read newline-delimited bytes with lossy UTF-8 decoding.
///
/// `BufReader::lines()` aborts on the first invalid UTF-8 byte, which breaks
/// the protocol on non-UTF-8 Windows locales whenever Python writes a Chinese
/// profile name or error message to the pipe.
fn spawn_line_reader<R: Read + Send + 'static>(pipe: R) -> (Receiver<String>, JoinHandle<()>) {
    let (tx, rx): (Sender<String>, Receiver<String>) = mpsc::channel();
    let handle = thread::spawn(move || {
        let mut reader = BufReader::new(pipe);
        let mut buffer = Vec::new();
        loop {
            buffer.clear();
            match reader.read_until(b'\n', &mut buffer) {
                Ok(0) | Err(_) => return,
                Ok(_) => {
                    if buffer.last() == Some(&b'\n') {
                        buffer.pop();
                    }
                    let line = String::from_utf8_lossy(&buffer).into_owned();
                    if tx.send(line).is_err() {
                        return;
                    }
                }
            }
        }
    });
    (rx, handle)
}

/// Wait at most `timeout` for a reader thread, then detach it.
fn join_bounded(handle: JoinHandle<()>, timeout: Duration) {
    let deadline = Instant::now() + timeout;
    while !handle.is_finished() && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(5));
    }
    // Dropping an unfinished handle detaches the thread; it ends on EOF anyway.
}

/// Take everything currently queued, joined back into newline-terminated text.
fn drain_pending(rx: &Receiver<String>) -> String {
    let mut out = String::new();
    while let Ok(line) = rx.try_recv() {
        out.push_str(&line);
        out.push('\n');
    }
    out
}

/// Collect lines until the stream stays quiet for `window`, or the deadline passes.
///
/// The window restarts on every line, so a burst is collected in full, while a
/// silent stream costs one window rather than the whole budget.
fn drain_settling(rx: &Receiver<String>, window: Duration) -> String {
    let deadline = Instant::now() + window * 4;
    let mut out = String::new();
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return out;
        }
        match rx.recv_timeout(window.min(remaining)) {
            Ok(line) => {
                out.push_str(&line);
                out.push('\n');
            }
            Err(RecvTimeoutError::Timeout) => return out,
            Err(RecvTimeoutError::Disconnected) => return out,
        }
    }
}

/// Warm sidecar workers, shared across commands via Tauri managed state.
pub struct SidecarPool {
    idle: Mutex<VecDeque<Worker>>,
    active: ActiveSlots,
    diagnostics_store: Mutex<Option<DiagnosticStore>>,
}

impl SidecarPool {
    pub fn new() -> Self {
        Self {
            idle: Mutex::new(VecDeque::new()),
            active: ActiveSlots::new(),
            diagnostics_store: Mutex::new(None),
        }
    }

    /// Attach the bridge's diagnostic store so late stderr collected on error
    /// and shutdown paths can be persisted instead of lost.
    pub fn attach_diagnostics(&self, store: DiagnosticStore) {
        let mut slot = self.diagnostics_store.lock().unwrap_or_else(|e| e.into_inner());
        *slot = Some(store);
    }

    fn late_stderr_context(request_line: &str) -> (&'static str, String) {
        let parsed = serde_json::from_str::<serde_json::Value>(request_line).ok();
        let method = parsed
            .as_ref()
            .and_then(|value| value.get("method"))
            .and_then(serde_json::Value::as_str)
            .filter(|method| !method.is_empty())
            .unwrap_or("sidecar.exchange");
        // Keep the method static only when it matches a known safe label;
        // normalize_event rejects unsafe methods anyway.
        let request_id = parsed
            .as_ref()
            .and_then(|value| value.get("id"))
            .and_then(serde_json::Value::as_str)
            .unwrap_or("bridge-late-stderr")
            .to_string();
        let method = match method {
            "desktop.data" => "desktop.data",
            "health.status" => "health.status",
            _ => "sidecar.exchange",
        };
        (method, request_id)
    }

    /// Run one request on a warm worker, spawning one if none is free.
    ///
    /// `spawn` is a factory rather than a stored command because a `StdCommand`
    /// cannot be cloned, and the Tauri sidecar path is resolved per call.
    #[allow(dead_code)]
    pub fn run<F>(
        &self,
        spawn: F,
        request_line: String,
        timeout: Duration,
    ) -> Result<SidecarProcessOutput, SidecarRunnerError>
    where
        F: FnOnce() -> Result<StdCommand, SidecarRunnerError>,
    {
        self.run_with_cancel(spawn, request_line, timeout, &AtomicBool::new(false))
    }

    /// Same as `run`, but polls `cancel` so an abandoned IPC future stops
    /// waiting on a worker promptly instead of holding it until timeout.
    pub fn run_with_cancel<F>(
        &self,
        spawn: F,
        request_line: String,
        timeout: Duration,
        cancel: &AtomicBool,
    ) -> Result<SidecarProcessOutput, SidecarRunnerError>
    where
        F: FnOnce() -> Result<StdCommand, SidecarRunnerError>,
    {
        let _slot = self.active.acquire(timeout)?;
        let mut worker = match self.take_idle() {
            Some(worker) => worker,
            None => Worker::spawn(spawn()?)?,
        };

        match worker.exchange(&request_line, timeout, cancel) {
            Ok(output) => {
                if worker.is_healthy() {
                    worker.absorb_late_stderr();
                    self.put_idle(worker);
                } else {
                    let (method, request_id) = Self::late_stderr_context(&request_line);
                    let late = worker.shutdown();
                    self.persist_late_stderr_with(&late, method, &request_id);
                }
                Ok(output)
            }
            Err(error) => {
                // A worker that timed out or was cancelled is still mid-request:
                // its next response would answer the wrong caller. Never reuse it.
                let (method, request_id) = Self::late_stderr_context(&request_line);
                let late = worker.shutdown();
                self.persist_late_stderr_with(&late, method, &request_id);
                if late.trim().is_empty() {
                    Err(error)
                } else {
                    Err(SidecarRunnerError::WithStderr(Box::new(error), late))
                }
            }
        }
    }

    fn persist_late_stderr_with(&self, stderr: &str, method: &str, request_id: &str) {
        if stderr.trim().is_empty() {
            return;
        }
        let store = self
            .diagnostics_store
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        if let Some(store) = store {
            store.append_sidecar_stderr_events(stderr, method, request_id);
        }
    }

    fn take_idle(&self) -> Option<Worker> {
        let mut idle = self.idle.lock().unwrap_or_else(|e| e.into_inner());
        while let Some(mut worker) = idle.pop_front() {
            if worker.is_healthy() {
                return Some(worker);
            }
            // Dropped while idle -- discard and try the next one.
            drop(idle);
            let _ = worker.shutdown();
            idle = self.idle.lock().unwrap_or_else(|e| e.into_inner());
        }
        None
    }

    fn put_idle(&self, worker: Worker) {
        let mut idle = self.idle.lock().unwrap_or_else(|e| e.into_inner());
        if idle.len() >= MAX_IDLE_WORKERS {
            drop(idle);
            let _ = worker.shutdown();
            return;
        }
        idle.push_back(worker);
    }

    /// Stop every pooled worker. Called when the app shuts down.
    pub fn shutdown(&self) {
        let drained: Vec<Worker> = self
            .idle
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .drain(..)
            .collect();
        for worker in drained {
            let late = worker.shutdown();
            self.persist_late_stderr_with(&late, "sidecar.exchange", "bridge-late-stderr");
        }
    }

    #[cfg(test)]
    fn idle_count(&self) -> usize {
        self.idle.lock().map(|idle| idle.len()).unwrap_or(0)
    }
}

impl Default for SidecarPool {
    fn default() -> Self {
        Self::new()
    }
}

impl Drop for SidecarPool {
    fn drop(&mut self) {
        self.shutdown();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A stand-in sidecar: reads NDJSON lines, echoes a response, and can be told
    /// to emit diagnostics, stall, or exit -- the behaviours the pool must handle.
    fn echo_worker_command() -> StdCommand {
        let mut command = StdCommand::new(if cfg!(windows) { "python" } else { "python3" });
        command.arg("-c").arg(ECHO_WORKER_SOURCE);
        command
    }

    const ECHO_WORKER_SOURCE: &str = r#"
import json, sys, time
for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    request = json.loads(raw)
    behaviour = request.get("behaviour")
    if behaviour == "stall":
        time.sleep(30)
    if behaviour == "exit":
        sys.exit(0)
    for note in request.get("diagnostics", []):
        print(json.dumps({"note": note}), file=sys.stderr, flush=True)
    print(json.dumps({"id": request.get("id"), "ok": True}), flush=True)
"#;

    fn request(id: &str) -> String {
        format!(r#"{{"id":"{id}"}}"#)
    }

    #[test]
    fn reuses_one_worker_across_requests() {
        let pool = SidecarPool::new();

        for index in 0..3 {
            let output = pool
                .run(
                    || Ok(echo_worker_command()),
                    request(&format!("request-{index}")),
                    Duration::from_secs(10),
                )
                .expect("exchange succeeds");
            assert!(output.stdout.contains(&format!("request-{index}")));
        }

        assert_eq!(pool.idle_count(), 1, "the worker should have been reused, not respawned");
    }

    #[test]
    fn no_diagnostic_line_is_lost_across_reused_workers() {
        // Attribution is best-effort -- stdout and stderr are separate pipes read
        // by separate threads, so write order does not guarantee delivery order,
        // and a late line is carried into the next exchange. What must never
        // happen is a line disappearing: each one is a diagnostics-log record.
        let pool = SidecarPool::new();
        let mut seen = String::new();

        for index in 0..5 {
            let output = pool
                .run(
                    || Ok(echo_worker_command()),
                    format!(r#"{{"id":"req-{index}","diagnostics":["note-{index}"]}}"#),
                    Duration::from_secs(10),
                )
                .expect("exchange succeeds");
            seen.push_str(&output.stderr);
        }

        for index in 0..5 {
            assert!(
                seen.contains(&format!("note-{index}")),
                "diagnostic note-{index} was dropped: {seen}"
            );
        }
    }

    #[test]
    fn a_timed_out_worker_is_destroyed_rather_than_reused() {
        // Its next response would answer the wrong caller.
        let pool = SidecarPool::new();

        let error = pool
            .run(
                || Ok(echo_worker_command()),
                r#"{"id":"stalls","behaviour":"stall"}"#.to_string(),
                Duration::from_millis(200),
            )
            .expect_err("stalling request times out");

        assert_eq!(error, SidecarRunnerError::Timeout);
        assert_eq!(pool.idle_count(), 0, "a mid-request worker must not be pooled");
    }

    #[test]
    fn a_worker_that_exits_is_not_pooled() {
        let pool = SidecarPool::new();

        let error = pool
            .run(
                || Ok(echo_worker_command()),
                r#"{"id":"exits","behaviour":"exit"}"#.to_string(),
                Duration::from_secs(10),
            )
            .expect_err("a worker that exits mid-request reports failure");

        assert_eq!(error, SidecarRunnerError::Io);
        assert_eq!(pool.idle_count(), 0);
    }

    #[cfg(unix)]
    #[test]
    fn shutdown_kills_a_stalled_launchers_child() {
        let mut command = StdCommand::new("python3");
        command.arg("-c").arg(r#"
import subprocess, sys, time
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
print(child.pid, flush=True)
time.sleep(60)
"#);
        let worker = Worker::spawn(command).expect("launcher starts");
        let child_pid: i32 = worker.stdout_rx.recv_timeout(Duration::from_secs(10))
            .expect("launcher reports its child").parse().unwrap();
        worker.shutdown();
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if unsafe { libc::kill(child_pid, 0) } == -1 {
                assert_eq!(std::io::Error::last_os_error().raw_os_error(), Some(libc::ESRCH));
                break;
            }
            assert!(Instant::now() < deadline, "launcher child survived shutdown");
            thread::sleep(Duration::from_millis(20));
        }
    }

    #[test]
    fn recovers_after_a_worker_dies() {
        let pool = SidecarPool::new();

        let _ = pool.run(
            || Ok(echo_worker_command()),
            r#"{"id":"exits","behaviour":"exit"}"#.to_string(),
            Duration::from_secs(10),
        );
        let output = pool
            .run(
                || Ok(echo_worker_command()),
                request("after-death"),
                Duration::from_secs(10),
            )
            .expect("the pool spawns a replacement");

        assert!(output.stdout.contains("after-death"));
    }

    #[test]
    fn a_response_larger_than_the_pipe_buffer_does_not_deadlock() {
        // The previous implementation read the child's pipes only after it
        // exited, so a large response filled the buffer and wedged both sides.
        let pool = SidecarPool::new();
        let mut command = StdCommand::new(if cfg!(windows) { "python" } else { "python3" });
        command.arg("-c").arg(
            r#"
import json, sys
for raw in sys.stdin:
    print(json.dumps({"id": "big", "payload": "x" * 400000}), flush=True)
"#,
        );

        let output = pool
            .run(|| Ok(command), request("big"), Duration::from_secs(20))
            .expect("a large response is delivered");

        assert!(output.stdout.len() > 300_000);
    }

    /// The packaged sidecar, if it has been built. Skipped otherwise so a fresh
    /// clone can still run the suite.
    fn packaged_sidecar_command() -> Option<StdCommand> {
        // The filename carries the target triple, which is not exposed to the
        // test binary, so the directory is scanned instead.
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("binaries");
        let entry = std::fs::read_dir(dir).ok()?.flatten().find(|entry| {
            entry
                .file_name()
                .to_str()
                .is_some_and(|name| name.starts_with("theprivator-sidecar-"))
        })?;
        Some(StdCommand::new(entry.path()))
    }

    #[test]
    fn reuses_the_real_sidecar_across_requests() {
        // The stub above proves the pool's own protocol handling. This proves the
        // thing it will actually talk to keeps answering on a reused stdin --
        // which is the whole premise of pooling rather than respawning.
        let Some(_) = packaged_sidecar_command() else {
            eprintln!("skipping: packaged sidecar not built");
            return;
        };
        let pool = SidecarPool::new();

        for index in 0..3 {
            let output = pool
                .run(
                    || packaged_sidecar_command().ok_or(SidecarRunnerError::Unavailable),
                    format!(
                        r#"{{"id":"pool-{index}","method":"health.status","params":{{}}}}"#
                    ),
                    Duration::from_secs(30),
                )
                .expect("the packaged sidecar answers");

            assert_eq!(output.exit_code, Some(0));
            assert!(
                output.stdout.contains(&format!("pool-{index}")),
                "response did not echo the request id: {}",
                output.stdout
            );
        }

        assert_eq!(
            pool.idle_count(),
            1,
            "the real sidecar should have been reused, not respawned per request"
        );
    }

    #[test]
    fn idle_workers_are_capped() {
        let pool = SidecarPool::new();
        let mut workers = Vec::new();
        // Independent literal bound: if the cap is raised or removed, this test
        // must fail rather than moving the expected value with the implementation.
        for _ in 0..6 {
            workers.push(Worker::spawn(echo_worker_command()).expect("worker spawns"));
        }
        for worker in workers {
            pool.put_idle(worker);
        }

        assert_eq!(pool.idle_count(), 4);
    }
}
