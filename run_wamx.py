"""打包入口。主进程提供本地服务，独立的 Mac 更新进程等主窗口退出再安装。"""
import sys

if __name__ == "__main__":
    if sys.platform == "darwin" and sys.argv[1:2] == ["--mac-update"]:
        from qcmix.mac_update import main as apply_update
        raise SystemExit(apply_update(int(sys.argv[2]), sys.argv[3], sys.argv[4]))

    from qcmix.serve import main
    main()
