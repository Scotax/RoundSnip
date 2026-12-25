# Developing RoundSnip on Windows

This source snapshot contains the Python application, C# launcher, tests, build scripts, notices, Aditor engine source, templates and the small upstream fixtures used by the Python tests. It excludes personal settings, the active runtime, credentials and downloaded model weights.

## Local setup

Use a fresh developer folder, a matching **13.0.0 Full** Windows archive and a writable local directory. Extract the Full archive somewhere separate. The optional Links ZIP is needed for the local download integration tests. Verify the files against the release checksums before use. Run the following in PowerShell from the source folder, substituting your local paths.

```powershell
.\bootstrap.ps1 -Full 'D:\Apps\RoundSnip-Full' -LinksPack 'D:\Packages\RoundSnip-13.0.0-Links.zip'
.\run-checks.ps1 -Quick
.\run-checks.ps1
& '.\Start RoundSnip.cmd'
```

Omit the Links parameter to run just the quick tests. Bootstrap checks the pinned hashes and copies dependencies only into missing paths. It leaves incompatible files alone. No global Python or pip installation is needed. For the full suite, the local test server must be able to bind to loopback. Use the scripts in a test checkout separate from your working projects. 

## Clean release

From that checkout, install optional pack inputs through Studio → System if building those packs. Use a 64-bit Windows installation with the .NET Framework C# compiler and 7-Zip.

```powershell
.\runtime\python.exe -B dev_boot.py --build --check-only
.\runtime\python.exe -B dev_boot.py --build
.\runtime\python.exe -B dev_boot.py --build --lite
.\runtime\python.exe -B dev_boot.py --build --minimal
.\runtime\python.exe -B release_tools.py
```

Outputs appear in `outputs/Windows`. Build into a fresh checkout for subsequent versions. Update dependency and upstream manifests only after reviewing the corresponding input changes. Keep upstream content byte-for-byte unchanged when rebuilding the pinned version. Source archives use a fixed allowlist. Add new modules, fixtures and tests explicitly when they become dependencies.

## Checks before publishing

- Run the full suite. Test the extracted package from a clean, writable directory on a second Windows machine. Check the launcher and playback, local export, interrupted queue recovery and caption toggles. The executable is unsigned.
- Use representative recordings and preserve a separate set for accuracy evaluation. Include false positives and missed moments in reports. Avoid sharing footage or channel credentials in bug reports.
- Test private upload only on an authorized account with content you can share. Confirm the destination, audience, visibility, scheduled release and upload status.
- Check third-party notices and corresponding source material for the binaries, including the selected FFmpeg build. Choose licensing terms for original code before presenting the project as open source. This snapshot does not grant a new software license.
- For a GitHub release, use the extracted Source ZIP as the repository root. Attach the Windows archives, optional pack ZIPs, source archive and checksum list as release assets for `v13.0.0`. Keep all personal folders and credentials outside the repository.
