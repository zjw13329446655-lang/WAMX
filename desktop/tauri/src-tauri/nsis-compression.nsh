; Skip Tauri's /SOLID block in tauri.conf.json and turn on per-file
; compression here. The offline model and the media tools together
; exceed the size NSIS can stage as a single uncompressed block.
SetCompress auto
FileBufSize 8
