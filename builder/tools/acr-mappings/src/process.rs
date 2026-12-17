//! The game process, opened with `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION` only (the same
//! access as acr-rewind's `acr_probe`). There is no write, allocate, thread or inject capability.

use acr_ue::mem::Memory;
use anyhow::{bail, Result};
use std::collections::HashMap;
use std::sync::Mutex;

const PAGE: usize = 0x1000;

#[derive(Clone, Debug)]
pub struct ModuleEntry {
    pub name: String,
    pub base: usize,
}

#[derive(Clone, Debug)]
pub struct ProcessEntry {
    pub pid: u32,
    pub name: String,
}

#[cfg(windows)]
mod imp {
    use super::*;
    use std::mem::size_of;
    use windows::Win32::Foundation::{CloseHandle, HANDLE, STILL_ACTIVE};
    use windows::Win32::System::Diagnostics::Debug::ReadProcessMemory;
    use windows::Win32::System::Diagnostics::ToolHelp::{
        CreateToolhelp32Snapshot, Module32FirstW, Module32NextW, Process32FirstW, Process32NextW, MODULEENTRY32W,
        PROCESSENTRY32W, TH32CS_SNAPMODULE, TH32CS_SNAPMODULE32, TH32CS_SNAPPROCESS,
    };
    use windows::Win32::System::Threading::{
        GetExitCodeProcess, OpenProcess, PROCESS_ACCESS_RIGHTS, PROCESS_QUERY_INFORMATION, PROCESS_VM_READ,
    };

    /// The only access rights ever requested.
    pub const ACCESS: PROCESS_ACCESS_RIGHTS = PROCESS_ACCESS_RIGHTS(PROCESS_VM_READ.0 | PROCESS_QUERY_INFORMATION.0);

    struct Handle(HANDLE);
    // SAFETY: a process handle may be used from any thread; ReadProcessMemory is thread-safe.
    unsafe impl Send for Handle {}
    unsafe impl Sync for Handle {}

    impl Drop for Handle {
        fn drop(&mut self) {
            // SAFETY: the handle came from OpenProcess / CreateToolhelp32Snapshot and is closed once.
            unsafe {
                let _ = CloseHandle(self.0);
            }
        }
    }

    fn wide_to_string(w: &[u16]) -> String {
        let n = w.iter().position(|&c| c == 0).unwrap_or(w.len());
        String::from_utf16_lossy(&w[..n])
    }

    pub fn list_processes() -> Result<Vec<ProcessEntry>> {
        // SAFETY: snapshot handle is wrapped (closed on drop); the entry is correctly sized.
        unsafe {
            let snap = Handle(CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)?);
            let mut e = PROCESSENTRY32W { dwSize: size_of::<PROCESSENTRY32W>() as u32, ..Default::default() };
            let mut out = Vec::new();
            if Process32FirstW(snap.0, &mut e).is_ok() {
                loop {
                    out.push(ProcessEntry { pid: e.th32ProcessID, name: wide_to_string(&e.szExeFile) });
                    if Process32NextW(snap.0, &mut e).is_err() {
                        break;
                    }
                }
            }
            Ok(out)
        }
    }

    pub struct RemoteProcess {
        handle: Handle,
        pub pid: u32,
    }

    impl RemoteProcess {
        pub fn open(pid: u32) -> Result<Self> {
            // SAFETY: plain OpenProcess call; the handle is owned by `Handle`.
            let h = unsafe { OpenProcess(ACCESS, false, pid) }
                .map_err(|e| anyhow::anyhow!("OpenProcess({pid}, VM_READ|QUERY_INFORMATION): {e}"))?;
            Ok(Self { handle: Handle(h), pid })
        }

        pub fn is_alive(&self) -> bool {
            let mut code = 0u32;
            // SAFETY: valid handle with PROCESS_QUERY_INFORMATION; `code` is a valid out-pointer.
            unsafe { GetExitCodeProcess(self.handle.0, &mut code) }.is_ok() && code == STILL_ACTIVE.0 as u32
        }

        pub fn modules(&self) -> Result<Vec<ModuleEntry>> {
            // ERROR_BAD_LENGTH is transient while the target loads modules; retry briefly.
            let mut last = None;
            for _ in 0..8 {
                // SAFETY: snapshot handle is wrapped; entry struct is correctly sized.
                let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid) };
                let snap = match snap {
                    Ok(s) => Handle(s),
                    Err(e) => {
                        last = Some(e);
                        std::thread::sleep(std::time::Duration::from_millis(50));
                        continue;
                    }
                };
                let mut e = MODULEENTRY32W { dwSize: size_of::<MODULEENTRY32W>() as u32, ..Default::default() };
                let mut out = Vec::new();
                // SAFETY: see above.
                unsafe {
                    if Module32FirstW(snap.0, &mut e).is_ok() {
                        loop {
                            out.push(ModuleEntry { name: wide_to_string(&e.szModule), base: e.modBaseAddr as usize });
                            if Module32NextW(snap.0, &mut e).is_err() {
                                break;
                            }
                        }
                    }
                }
                return Ok(out);
            }
            bail!("module snapshot of pid {} failed: {:?}", self.pid, last)
        }

        pub fn read(&self, addr: usize, buf: &mut [u8]) -> bool {
            if buf.is_empty() {
                return true;
            }
            if addr.checked_add(buf.len()).is_none() {
                return false;
            }
            let mut n = 0usize;
            // SAFETY: the kernel validates the remote range; `buf` is a valid destination.
            let ok = unsafe {
                ReadProcessMemory(self.handle.0, addr as *const _, buf.as_mut_ptr().cast(), buf.len(), Some(&mut n))
            };
            ok.is_ok() && n == buf.len()
        }
    }

    /// `InitializeSRWLock` / `RtlInitializeSRWLock` addresses (the FNamePool "dumper7" scan looks
    /// for calls to them). System DLLs share their base across processes within a boot session.
    pub fn srwlock_fns() -> Vec<usize> {
        use windows::core::{s, w};
        use windows::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};
        let mut out = Vec::new();
        for (module, func) in [
            (w!("kernel32.dll"), s!("InitializeSRWLock")),
            (w!("kernelbase.dll"), s!("InitializeSRWLock")),
            (w!("ntdll.dll"), s!("RtlInitializeSRWLock")),
        ] {
            // SAFETY: lookups of already-loaded system modules in this process.
            unsafe {
                if let Ok(h) = GetModuleHandleW(module) {
                    if let Some(p) = GetProcAddress(h, func) {
                        out.push(p as usize);
                    }
                }
            }
        }
        out
    }
}

// fork extension: Linux (the game under Proton), with srwlock_fns_in / pe_export below
#[cfg(target_os = "linux")]
mod imp {
    //! Linux (the game under Proton/Wine is an ordinary Linux process): /proc/<pid>/mem opened read-only,
    //! the PE images Wine mapped from /proc/<pid>/maps. Reading another process's memory needs the
    //! same permission as ptrace (same user, and kernel.yama.ptrace_scope 0, or CAP_SYS_PTRACE).
    use super::*;
    use std::fs::File;
    use std::os::unix::fs::FileExt;

    fn name_of(pid: &str) -> Option<String> {
        // Wine puts the Windows command line in argv: argv[0] is the exe's Windows path
        let cmd = std::fs::read(format!("/proc/{pid}/cmdline")).ok()?;
        let argv0 = String::from_utf8_lossy(cmd.split(|&b| b == 0).next().unwrap_or(&[])).to_string();
        let base = argv0.rsplit(['\\', '/']).next().unwrap_or("").trim().to_string();
        if base.is_empty() {
            std::fs::read_to_string(format!("/proc/{pid}/comm")).ok().map(|c| c.trim().to_string())
        } else {
            Some(base)
        }
    }

    pub fn list_processes() -> Result<Vec<ProcessEntry>> {
        let mut out = Vec::new();
        for e in std::fs::read_dir("/proc")?.flatten() {
            let f = e.file_name();
            let Some(pid) = f.to_str().filter(|s| s.bytes().all(|b| b.is_ascii_digit())) else {
                continue;
            };
            let Ok(n) = pid.parse::<u32>() else { continue };
            if let Some(name) = name_of(pid) {
                out.push(ProcessEntry { pid: n, name });
            }
            // the kernel's short name too (Wine sets it to the exe name)
            if let Ok(comm) = std::fs::read_to_string(format!("/proc/{pid}/comm")) {
                out.push(ProcessEntry { pid: n, name: comm.trim().to_string() });
            }
        }
        Ok(out)
    }

    pub struct RemoteProcess {
        mem: File,
        pub pid: u32,
    }

    impl RemoteProcess {
        pub fn open(pid: u32) -> Result<Self> {
            match File::open(format!("/proc/{pid}/mem")) {
                Ok(mem) => Ok(Self { mem, pid }),
                Err(e) if matches!(e.raw_os_error(), Some(1) | Some(13)) => {
                    let scope = std::fs::read_to_string("/proc/sys/kernel/yama/ptrace_scope")
                        .map(|s| s.trim().to_string())
                        .unwrap_or_else(|_| "?".into());
                    bail!(
                        "reading the memory of pid {pid} is not allowed ({e}); kernel.yama.ptrace_scope is {scope}. \
                         Allow it until the next reboot with `sudo sysctl kernel.yama.ptrace_scope=0` and run again"
                    )
                }
                Err(e) => bail!("opening /proc/{pid}/mem: {e}"),
            }
        }

        pub fn is_alive(&self) -> bool {
            std::fs::read_to_string(format!("/proc/{}/stat", self.pid))
                .ok()
                .and_then(|s| s.rsplit_once(") ").map(|(_, rest)| !rest.starts_with('Z') && !rest.starts_with('X')))
                .unwrap_or(false)
        }

        /// Each PE image Wine mapped from a file: its lowest mapping at file offset 0 that starts with "MZ".
        pub fn modules(&self) -> Result<Vec<ModuleEntry>> {
            let maps = std::fs::read_to_string(format!("/proc/{}/maps", self.pid))?;
            let mut found: HashMap<String, ModuleEntry> = HashMap::new();
            for line in maps.lines() {
                let mut f = line.split_whitespace();
                let (Some(range), Some(_perms), Some(offset), Some(_dev), Some(_inode)) =
                    (f.next(), f.next(), f.next(), f.next(), f.next())
                else {
                    continue;
                };
                let path = f.collect::<Vec<_>>().join(" ");
                let path = path.strip_suffix(" (deleted)").unwrap_or(&path);
                let name = path.rsplit('/').next().unwrap_or("");
                let lower = name.to_ascii_lowercase();
                if !(lower.ends_with(".exe") || lower.ends_with(".dll")) || u64::from_str_radix(offset, 16) != Ok(0) {
                    continue;
                }
                let Some(base) = range.split('-').next().and_then(|a| usize::from_str_radix(a, 16).ok()) else {
                    continue;
                };
                if found.get(&lower).is_some_and(|m| m.base <= base) {
                    continue;
                }
                let mut mz = [0u8; 2];
                if self.read(base, &mut mz) && &mz == b"MZ" {
                    found.insert(lower, ModuleEntry { name: name.to_string(), base });
                }
            }
            if found.is_empty() {
                bail!("no PE modules mapped in pid {} (yet)", self.pid);
            }
            Ok(found.into_values().collect())
        }

        pub fn read(&self, addr: usize, buf: &mut [u8]) -> bool {
            if buf.is_empty() {
                return true;
            }
            if addr.checked_add(buf.len()).is_none() {
                return false;
            }
            let mut done = 0usize;
            while done < buf.len() {
                match self.mem.read_at(&mut buf[done..], (addr + done) as u64) {
                    Ok(0) | Err(_) => return false,
                    Ok(n) => done += n,
                }
            }
            true
        }
    }

    /// Not known without the target: see `srwlock_fns_in`, which reads them from its export tables.
    pub fn srwlock_fns() -> Vec<usize> {
        Vec::new()
    }
}

#[cfg(not(any(windows, target_os = "linux")))]
mod imp {
    use super::*;
    pub struct RemoteProcess {
        pub pid: u32,
    }
    impl RemoteProcess {
        pub fn open(_pid: u32) -> Result<Self> {
            bail!("acr-mappings supports Windows and Linux only")
        }
        pub fn is_alive(&self) -> bool {
            false
        }
        pub fn modules(&self) -> Result<Vec<ModuleEntry>> {
            bail!("acr-mappings supports Windows and Linux only")
        }
        pub fn read(&self, _addr: usize, _buf: &mut [u8]) -> bool {
            false
        }
    }
    pub fn list_processes() -> Result<Vec<ProcessEntry>> {
        bail!("acr-mappings supports Windows and Linux only")
    }
    pub fn srwlock_fns() -> Vec<usize> {
        Vec::new()
    }
}

pub use imp::{list_processes, srwlock_fns, RemoteProcess};

/// Pids of processes named `name` (case-insensitive), each once.
pub fn find_pids(name: &str) -> Result<Vec<u32>> {
    let mut pids: Vec<u32> =
        list_processes()?.into_iter().filter(|p| p.name.eq_ignore_ascii_case(name)).map(|p| p.pid).collect();
    pids.sort_unstable();
    pids.dedup();
    Ok(pids)
}

/// `InitializeSRWLock` / `RtlInitializeSRWLock` as the target process sees them. On Windows the
/// system DLLs share their base across processes, so this process's own addresses; elsewhere (Wine
/// under Linux) they are read from the export tables of the target's own DLLs.
pub fn srwlock_fns_in(mem: &dyn Memory, modules: &[ModuleEntry]) -> Vec<usize> {
    if cfg!(windows) {
        return srwlock_fns();
    }
    let mut out = Vec::new();
    for (module, func) in [
        ("kernel32.dll", "InitializeSRWLock"),
        ("kernelbase.dll", "InitializeSRWLock"),
        ("ntdll.dll", "RtlInitializeSRWLock"),
    ] {
        if let Some(m) = modules.iter().find(|m| m.name.eq_ignore_ascii_case(module)) {
            if let Some(a) = pe_export(mem, m.base, func) {
                out.push(a);
            }
        }
    }
    out
}

/// Address of the export `func` of the PE image at `base` (None if missing or a forwarder).
pub fn pe_export(mem: &dyn Memory, base: usize, func: &str) -> Option<usize> {
    let u32_at = |a: usize| -> Option<u32> {
        let mut b = [0u8; 4];
        mem.read(a, &mut b).then(|| u32::from_le_bytes(b))
    };
    let u16_at = |a: usize| -> Option<u16> {
        let mut b = [0u8; 2];
        mem.read(a, &mut b).then(|| u16::from_le_bytes(b))
    };
    if u16_at(base)? != 0x5A4D {
        return None;
    }
    let nt = base + u32_at(base + 0x3C)? as usize;
    if u32_at(nt)? != 0x4550 {
        return None;
    }
    let opt = nt + 24;
    let dirs = match u16_at(opt)? {
        0x20B => opt + 112, // PE32+
        0x10B => opt + 96,  // PE32
        _ => return None,
    };
    let (dir_rva, dir_size) = (u32_at(dirs)? as usize, u32_at(dirs + 4)? as usize);
    if dir_rva == 0 {
        return None;
    }
    let dir = base + dir_rva;
    let n_names = u32_at(dir + 0x18)? as usize;
    let (funcs, names, ords) =
        (base + u32_at(dir + 0x1C)? as usize, base + u32_at(dir + 0x20)? as usize, base + u32_at(dir + 0x24)? as usize);
    let want = func.as_bytes();
    for i in 0..n_names.min(1 << 16) {
        let name_at = base + u32_at(names + 4 * i)? as usize;
        let mut buf = vec![0u8; want.len() + 1];
        if !mem.read(name_at, &mut buf) || &buf[..want.len()] != want || buf[want.len()] != 0 {
            continue;
        }
        let ord = u16_at(ords + 2 * i)? as usize;
        let rva = u32_at(funcs + 4 * ord)? as usize;
        if rva >= dir_rva && rva < dir_rva + dir_size {
            return None; // forwarder string, not code
        }
        return Some(base + rva);
    }
    None
}

/// Adapts the remote process to `acr_ue`'s [`Memory`] with a page cache (reflection walks touch
/// the same pages over and over). Writes always fail.
pub struct PageCache<'a> {
    inner: &'a RemoteProcess,
    pages: Mutex<HashMap<usize, Option<Box<[u8]>>>>,
    max_pages: usize,
}

impl<'a> PageCache<'a> {
    pub fn new(inner: &'a RemoteProcess, max_pages: usize) -> Self {
        Self { inner, pages: Mutex::new(HashMap::new()), max_pages: max_pages.max(16) }
    }

    /// Forgets every cached page (between polls of a still-initialising game).
    pub fn clear(&self) {
        if let Ok(mut p) = self.pages.lock() {
            p.clear();
        }
    }

    fn with_page<T>(&self, page: usize, f: impl FnOnce(&[u8]) -> T) -> Option<T> {
        let mut pages = self.pages.lock().ok()?;
        if !pages.contains_key(&page) {
            if pages.len() >= self.max_pages {
                pages.clear();
            }
            let mut buf = vec![0u8; PAGE].into_boxed_slice();
            let ok = self.inner.read(page, &mut buf);
            pages.insert(page, ok.then_some(buf));
        }
        pages.get(&page)?.as_deref().map(f)
    }

    /// Reads a large range in 1 MiB pieces, zero-filling unreadable pieces; `None` if nothing
    /// was readable.
    pub fn read_big(&self, addr: usize, len: usize) -> Option<Vec<u8>> {
        let mut out = vec![0u8; len];
        let mut any = false;
        for (i, chunk) in out.chunks_mut(1 << 20).enumerate() {
            let base = addr + i * (1 << 20);
            if self.inner.read(base, chunk) {
                any = true;
                continue;
            }
            for (j, page) in chunk.chunks_mut(PAGE).enumerate() {
                any |= self.inner.read(base + j * PAGE, page);
            }
        }
        any.then_some(out)
    }
}

impl Memory for PageCache<'_> {
    fn read(&self, addr: usize, buf: &mut [u8]) -> bool {
        if buf.is_empty() {
            return true;
        }
        if addr < 0x10000 || addr.checked_add(buf.len()).is_none() {
            return false;
        }
        if buf.len() > 16 * PAGE {
            return self.inner.read(addr, buf);
        }
        let mut done = 0usize;
        while done < buf.len() {
            let a = addr + done;
            let page = a & !(PAGE - 1);
            let off = a - page;
            let n = (PAGE - off).min(buf.len() - done);
            if self.with_page(page, |p| buf[done..done + n].copy_from_slice(&p[off..off + n])).is_none() {
                return false;
            }
            done += n;
        }
        true
    }

    fn write(&self, _addr: usize, _data: &[u8]) -> bool {
        false
    }
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;

    #[test]
    fn access_mask_is_read_only() {
        assert_eq!(imp::ACCESS.0, 0x0410, "PROCESS_VM_READ | PROCESS_QUERY_INFORMATION");
    }

    #[test]
    fn is_alive_tracks_exit() {
        let mut child = std::process::Command::new("ping")
            .args(["-n", "30", "127.0.0.1"])
            .stdout(std::process::Stdio::null())
            .spawn()
            .unwrap();
        let p = RemoteProcess::open(child.id()).unwrap();
        assert!(p.is_alive());
        child.kill().unwrap();
        child.wait().unwrap();
        assert!(!p.is_alive());
    }

    #[test]
    fn reads_own_process_and_never_writes() {
        let me = RemoteProcess::open(std::process::id()).unwrap();
        assert!(me.is_alive());
        let value: u64 = 0xA5A5_1234_5678_9ABC;
        let addr = &value as *const u64 as usize;
        let pc = PageCache::new(&me, 64);
        assert_eq!(pc.read_u64(addr), Some(value));
        assert!(!pc.write_u32(addr, 1));
        assert_eq!(value, 0xA5A5_1234_5678_9ABC);
        let exe = std::env::current_exe().unwrap();
        let name = exe.file_name().unwrap().to_string_lossy().into_owned();
        assert!(find_pids(&name).unwrap().contains(&std::process::id()));
        assert!(me.modules().unwrap().iter().any(|m| m.name.eq_ignore_ascii_case("kernel32.dll")));
    }
}

#[cfg(all(test, target_os = "linux"))]
mod linux_tests {
    use super::*;

    #[test]
    fn reads_own_process() {
        let me = RemoteProcess::open(std::process::id()).unwrap();
        assert!(me.is_alive());
        let value: u64 = 0x1122_3344_5566_7788;
        let mut buf = [0u8; 8];
        assert!(me.read(&value as *const u64 as usize, &mut buf));
        assert_eq!(u64::from_le_bytes(buf), value);
        assert!(!me.read(0x10, &mut buf), "unmapped memory reads as a failure");
    }

    #[test]
    fn finds_own_process_once() {
        let comm = std::fs::read_to_string("/proc/self/comm").unwrap();
        assert_eq!(find_pids(comm.trim()).unwrap().iter().filter(|&&p| p == std::process::id()).count(), 1);
    }
}

#[cfg(test)]
mod pe_tests {
    use super::*;

    struct Buf(Vec<u8>, usize);
    impl Memory for Buf {
        fn read(&self, addr: usize, buf: &mut [u8]) -> bool {
            let Some(off) = addr.checked_sub(self.1) else { return false };
            match self.0.get(off..off + buf.len()) {
                Some(s) => {
                    buf.copy_from_slice(s);
                    true
                }
                None => false,
            }
        }
        fn write(&self, _addr: usize, _data: &[u8]) -> bool {
            false
        }
    }

    /// A PE32+ image with exports: RtlInitializeSRWLock (code), InitializeSRWLock (forwarder).
    fn image(base: usize) -> Buf {
        let mut b = vec![0u8; 0x2000];
        let put32 = |b: &mut Vec<u8>, at: usize, v: u32| b[at..at + 4].copy_from_slice(&v.to_le_bytes());
        b[0..2].copy_from_slice(b"MZ");
        put32(&mut b, 0x3C, 0x80);
        put32(&mut b, 0x80, 0x4550);
        b[0x80 + 24..0x80 + 26].copy_from_slice(&0x20Bu16.to_le_bytes());
        let dirs = 0x80 + 24 + 112;
        let (dir, size) = (0x1000usize, 0x200usize);
        put32(&mut b, dirs, dir as u32);
        put32(&mut b, dirs + 4, size as u32);
        put32(&mut b, dir + 0x14, 2);
        put32(&mut b, dir + 0x18, 2);
        put32(&mut b, dir + 0x1C, 0x1100);
        put32(&mut b, dir + 0x20, 0x1110);
        put32(&mut b, dir + 0x24, 0x1120);
        put32(&mut b, 0x1100, 0x1800); // ordinal 0: code
        put32(&mut b, 0x1104, 0x1150); // ordinal 1: inside the export directory = forwarder
        put32(&mut b, 0x1110, 0x1130);
        put32(&mut b, 0x1114, 0x1170);
        b[0x1120..0x1122].copy_from_slice(&0u16.to_le_bytes());
        b[0x1122..0x1124].copy_from_slice(&1u16.to_le_bytes());
        b[0x1130..0x1130 + 21].copy_from_slice(b"RtlInitializeSRWLock\0");
        b[0x1170..0x1170 + 18].copy_from_slice(b"InitializeSRWLock\0");
        Buf(b, base)
    }

    #[test]
    fn export_lookup() {
        let base = 0x7000_0000;
        let mem = image(base);
        assert_eq!(pe_export(&mem, base, "RtlInitializeSRWLock"), Some(base + 0x1800));
        assert_eq!(pe_export(&mem, base, "InitializeSRWLock"), None, "forwarders are skipped");
        assert_eq!(pe_export(&mem, base, "Missing"), None);
        assert_eq!(pe_export(&mem, base, "RtlInitializeSRWLoc"), None, "whole names only");
        let mods = [ModuleEntry { name: "NTDLL.DLL".into(), base }];
        if !cfg!(windows) {
            assert_eq!(srwlock_fns_in(&mem, &mods), vec![base + 0x1800]);
        }
    }
}
