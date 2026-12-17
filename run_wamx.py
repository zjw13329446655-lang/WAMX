"""打包入口。独立更新进程不启动服务或加载用户库。"""
import sys

if __name__ == "__main__":
    if sys.platform == "win32" and sys.argv[1:2] == ["--prepare-windows-update"]:
        from qcmix.windows_update import main as prepare
        raise SystemExit(prepare(*sys.argv[2:]))

    if sys.platform == "darwin" and sys.argv[1:2] == ["--mac-update"]:
        from qcmix.mac_update import main as apply_update
        raise SystemExit(apply_update(int(sys.argv[2]), sys.argv[3], sys.argv[4]))

    from qcmix.serve import main
    main()
