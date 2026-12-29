fn main() {
    // v4.81：app 级命令 `set_material_theme`；v0.9.0 新增 `show_update_dialog`（页面把应用主题告诉壳，壳据此重设 Mica 明暗）。
    // Tauri v2 对「远程源页面」调用 app 命令同样走 ACL，所以必须声明 + capability 授权。
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new()
                .commands(&["set_material_theme", "show_update_dialog", "license_status", "license_activate", "license_meta", "open_license_url", "open_vora_url", "agent_manage", "dispatch_jianying", "restart_app", "restart_app_with_port", "open_logs_dir", "quit_app", "apply_update"])),
    )
    .expect("WAMX 壳构建脚本失败");
}
