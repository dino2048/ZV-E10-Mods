# Build and offline verification

Use ARM GCC/binutils (`arm-none-eabi-*`), Python 3.10+ and the Python Unicorn 2.x bindings. On Windows, set `ZVC_ARM_TOOLCHAIN` to the directory containing the toolchain executables. The compiler and linker produce `build/libzvm_preload.so` and `build/manifest.json`.

```powershell
python -B tools/build.py
python -B tools/test_install.py
python -B tests/check_firmware.py --minss-fixtures MINSS --view-fixtures VIEWS --wlan-fixtures WLAN
python -B tests/test_arm.py --minss-fixtures MINSS --view-fixtures VIEWS --wlan-fixtures WLAN
```

Use directories containing the following files from an existing backup and keep them outside version control. Pass `--firmware 2.03` to both firmware tools when using 2.03 libraries.

| Argument | Files |
| --- | --- |
| `MINSS` | `CautionConfig.so`, `libObj.so`, `viewUnified7.so` |
| `VIEWS` | `viewUnified2.so`, `viewUnified4.so` |
| `WLAN` | `libbackup.so`, `libWlanResource.so` |

The library files come from `/lib` in the backed-up `nflasha15` ext2 image. Extract them by filesystem path. The firmware checker verifies complete SHA-256 hashes and checks both factory and legacy `CautionConfig.so` forms. The Unicorn replay runs the built ARM library and selected original functions, installs the relevant PLT relocations, and models syscalls and the Backup service response.

The build checks ELF32 ARM ET_DYN, an executable `DT_INIT`, zero `DT_NEEDED`, zero unresolved imports, zero dynamic relocations, and the absence of writable-executable ELF segments. Installer tests use in-memory camera state and simulated toolkit responses. All commands above are independent of the camera connection.
