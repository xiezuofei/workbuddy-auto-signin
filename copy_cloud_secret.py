"""一次性将本机 WorkBuddy 会话中的单项复制到 macOS 剪贴板。

由用户手动运行并粘贴到 GitHub Secrets；不联网、不将凭据写入文件或终端。
使用原项目的客户端运行时处理加密凭据，并不实现登录或令牌续期。
"""

import subprocess
import sys

import signin


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in ("token", "uid", "clear"):
        print("用法：python3 copy_cloud_secret.py token|uid|clear")
        return 2
    if sys.platform != "darwin":
        print("此辅助工具仅支持 macOS；请在已登录 WorkBuddy 的 Mac 上运行。")
        return 2

    choice = args[0]
    try:
        if choice == "clear":
            value = ""
        else:
            signin._start_budget("auto")
            path, _ = signin.find_auth_file()
            if not path:
                raise signin.AuthError("MISSING_SESSION", "NO_SESSION")
            session = signin.load_session_retry(path)
            signin._validate_session(session)
            if choice == "token":
                value = signin.resolve_session(session)["auth"]["accessToken"]
            else:
                value = session["account"]["uid"]
        subprocess.run(["/usr/bin/pbcopy"], input=value.encode("utf-8"),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=10)
    except signin.AuthError as error:
        print("读取本机登录态失败：%s。请检查 WorkBuddy 登录和客户端版本。" % error.reason)
        return 1
    except Exception:
        # 不输出异常或凭据；剪贴板读取/写入错误也不应包含原始数据。
        print("读取登录态或写入剪贴板失败，请检查本机环境。")
        return 1

    if choice == "clear":
        print("已清空当前剪贴板。")
    else:
        name = "WORKBUDDY_ACCESS_TOKEN" if choice == "token" else "WORKBUDDY_UID"
        print("已复制 %s；请粘贴到 GitHub 同名 Secret，完成后清空剪贴板。" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
