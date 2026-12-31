fn main() -> Result<(), String> {
    tauri_build::build();
    #[cfg(target_os = "macos")]
    {
        // Unbundled dev/test executables need the same onedir runtime beside them.
        // Inside an .app, PyInstaller instead resolves Contents/Frameworks.
        let runtime = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("binaries/_internal");
        println!("cargo:rerun-if-changed=binaries/_internal");
        let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").ok_or("OUT_DIR is not set")?);
        // Cargo may put another crate-name directory between build/ and out/.
        let profile = out
            .ancestors()
            .find(|path| path.file_name() == Some(std::ffi::OsStr::new("build")))
            .and_then(std::path::Path::parent)
            .ok_or("could not locate the Cargo profile directory from OUT_DIR")?;
        for dir in [profile.to_path_buf(), profile.join("deps")] {
            let link = dir.join("_internal");
            if !runtime.exists() {
                continue;
            }
            std::fs::create_dir_all(&dir)
                .map_err(|error| format!("create Cargo runtime directory {}: {error}", dir.display()))?;
            match link.symlink_metadata() {
                Ok(metadata) if metadata.file_type().is_symlink() => {
                    // A restored cache can contain a symlink to a previous
                    // checkout, or a dangling symlink whose target is gone.
                    if std::fs::read_link(&link).ok().as_deref() == Some(runtime.as_path()) {
                        continue;
                    }
                    std::fs::remove_file(&link).map_err(|error| {
                        format!("remove stale runtime link {}: {error}", link.display())
                    })?;
                }
                Ok(metadata) if metadata.is_dir() => {
                    // A plain directory left by an older onedir layout would
                    // shadow the fresh runtime, so replace it with the link.
                    std::fs::remove_dir_all(&link).map_err(|error| {
                        format!("remove stale runtime directory {}: {error}", link.display())
                    })?;
                }
                Ok(metadata) => {
                    return Err(format!(
                        "unexpected _internal entry at {} (is_file={})",
                        link.display(),
                        metadata.is_file()
                    ));
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(error) => {
                    return Err(format!(
                        "inspect runtime link {}: {error}",
                        link.display()
                    ));
                }
            }
            std::os::unix::fs::symlink(&runtime, &link).map_err(|error| {
                format!("link sidecar runtime {} -> {}: {error}", link.display(), runtime.display())
            })?;
        }
    }
    Ok(())
}
