"""Windows NTFS 独占 ACL 辅助（仅 win32 调用；Linux / macOS 分支不进入本模块）。

设计口径（UV-7B 设计稿 §决策 1 / D-WIN 批次 1B-R1）：兜底秘密文件在 Windows 上不依赖
POSIX mode 位（Python 在 NTFS 上推断的 group / other 位不可靠），而以真实 DACL 判定：

- 允许主体：文件所有者（当前进程用户）、BUILTIN\\Administrators；
- 其余主体（Users、Everyone、Authenticated Users、Guest、SYSTEM 等）不得持有读 / 写 /
  删除 / 修改 / 改权限 / 改所有权权限；
- DACL 必须隔离继承（``SE_DACL_PROTECTED``），不得沿用父目录继承下来的宽松 ACE；
- ACL 读不到、所有者 / 当前身份解析不出、ACE 结构异常、无法枚举、判定不确定，
  一律 fail-closed，不放行、不把"检查失败"当作权限安全。

创建流程（R1）：秘密文件优先在创建时即经 ``SECURITY_ATTRIBUTES`` 携带一份显式受控的
``SECURITY_DESCRIPTOR`` / DACL（所有者 + Administrators，受控权限，DACL 隔离继承），
而不是先按父目录默认 ACL 建文件、再依赖事后取得 ``WRITE_DAC`` 收紧。创建后重新读取安全
描述符复核；若受控 DACL 未落地（部分受限环境在创建阶段强制沿用父目录继承 ACL），再以
持有 ``WRITE_DAC`` 的句柄走建后收紧兜底，收紧后二次复核；任一环节仍不满足独占边界即
fail-closed，并清除可能留下的半成品文件。

诚实边界：本模块不防御同一 OS 用户、相同权限的恶意程序；不解决管理员经提权取得所有权 /
备份还原等 OS 层面的绕过（那超出 DACL 可表达范围）。

实现只用标准库 ctypes 调 advapi32 / kernel32，不引入 pywin32 依赖。WinDLL 句柄
在函数内首次取用，Linux 导入本模块不触发本机 DLL 加载。
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from typing import Optional

# --------------------------------------------------------------------------- #
#  Win32 常量（advapi32 / security.h，取值对齐 [MS-DTYP] SECURITY_INFORMATION）
# --------------------------------------------------------------------------- #

SE_FILE_OBJECT = 1

OWNER_SECURITY_INFORMATION = 0x00000001
GROUP_SECURITY_INFORMATION = 0x00000002
DACL_SECURITY_INFORMATION = 0x00000004
SACL_SECURITY_INFORMATION = 0x00000008
LABEL_SECURITY_INFORMATION = 0x00000010
UNPROTECTED_DACL_SECURITY_INFORMATION = 0x20000000
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
ATTRIBUTE_SECURITY_INFORMATION = 0x00000020
SCOPE_SECURITY_INFORMATION = 0x00000040

#: SD Control 位：DACL 已受保护，不继承父目录 ACE（与上面 SECURITY_INFORMATION 位是两套编码）。
SE_DACL_PROTECTED = 0x1000

ACCESS_ALLOWED_ACE_TYPE = 0x00
ACCESS_DENIED_ACE_TYPE = 0x01
ACCESS_SYSTEM_AUDIT_ACE_TYPE = 0x02

ACL_REVISION = 2
TOKEN_QUERY = 0x0008
TokenUser = 1

#: CreateFileW 创建处置：文件不存在才创建，已存在则失败（拒绝覆盖既有正本，对齐 O_EXCL）。
CREATE_NEW = 1

#: 允许 ACE 中出现即视为越权的高危位：删除、改 DACL、改所有权。
_FORBIDDEN_MASK = 0x010000 | 0x040000 | 0x080000  # DELETE | WRITE_DAC | WRITE_OWNER

#: 非允许主体 ACE 中出现即视为持访问权的掩码（读 / 写 / 执行 / 属性 / 删除 / 控制）。
_ACCESS_MASK = (
    0x0001 |  # FILE_READ_DATA
    0x0002 |  # FILE_WRITE_DATA
    0x0004 |  # FILE_APPEND_DATA
    0x0008 |  # FILE_READ_EA
    0x0010 |  # FILE_WRITE_EA
    0x0020 |  # FILE_EXECUTE
    0x0080 |  # FILE_READ_ATTRIBUTES
    0x0100 |  # FILE_WRITE_ATTRIBUTES
    0x010000 |  # DELETE
    0x020000 |  # READ_CONTROL
    0x040000 |  # WRITE_DAC
    0x080000 |  # WRITE_OWNER
    0x100000  # SYNCHRONIZE
)

#: 写入时给允许主体的权限：读 / 写秘密文件，不含删除 / 改权限 / 改所有权。
FILE_GENERIC_READ = 0x120089
FILE_GENERIC_WRITE = 0x120116
_OWNER_GENERIC = FILE_GENERIC_READ | FILE_GENERIC_WRITE

#: CreateWellKnownSid：BUILTIN\Administrators。
WinBuiltinAdministratorsSid = 26

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
WRITE_DAC = 0x040000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
FILE_SHARE_RWX = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
#: 创建秘密文件时不共享：ACL 收紧与复核完成前，禁止其他进程打开 / 修改 / 删除。
FILE_SHARE_NONE = 0x00000000
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

#: 不透明 SID / ACL 指针（wintypes 未提供 PSID / PACL 别名）。
_PSID = ctypes.c_void_p
_PACL = ctypes.c_void_p


class WindowsAclError(RuntimeError):
    """NTFS ACL 无法核验：读取失败、身份不确定、结构异常或不满足独占边界。

    fail-closed：调用方必须拒绝使用该秘密文件，不得放行。
    """


# --------------------------------------------------------------------------- #
#  ctypes 结构
# --------------------------------------------------------------------------- #


class _ACE_HEADER(ctypes.Structure):
    _fields_ = [
        ("AceType", wintypes.BYTE),
        ("AceFlags", wintypes.BYTE),
        ("AceSize", wintypes.WORD),
    ]


class _ACCESS_ACE(ctypes.Structure):
    _fields_ = [
        ("Header", _ACE_HEADER),
        ("Mask", wintypes.DWORD),
        ("SidStart", wintypes.DWORD),
    ]


#: ``ACCESS_ALLOWED_ACE`` 内 SidStart 相对 ACE 基址的偏移（Header 4 + Mask 4）。
_ACE_SID_OFFSET = _ACCESS_ACE.SidStart.offset


#: ``ACL_SIZE_INFORMATION``（AclSizeInformation，信息类别 2）：ACE 计数与 ACL 占用。
#: 注意不能用 AclRevisionInformation（类别 1），其首字段是 ACL 版本号而非 ACE 计数。
#: 真实结构含三个 ULONG（AceCount / AclBytesInUse / AclBytesFree），长度 12 字节，
#: 少定义字段会导致 GetAclInformation 返回 ERROR_INSUFFICIENT_BUFFER(122)。
class _ACL_SIZE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("AceCount", wintypes.DWORD),
        ("AclBytesInUse", wintypes.DWORD),
        ("AclBytesFree", wintypes.DWORD),
    ]


#: ACL_INFORMATION_CLASS：AclRevisionInformation=1，AclSizeInformation=2。
_ACL_SIZE_INFO = 2


class _TOKEN_USER(ctypes.Structure):
    _fields_ = [
        ("User", _PSID),
    ]


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


_ADVAPI: Optional[ctypes.WinDLL] = None
_KERNEL32: Optional[ctypes.WinDLL] = None

#: 进程当前用户 SID 与 Administrators SID 的持久缓冲（SID 指针不能指向局部数组）。
_PROC_SID_BUF: Optional[ctypes.Array] = None
_PROC_SID: Optional[_PSID] = None
_ADMINS_SID_BUF: Optional[ctypes.Array] = None
_ADMINS_SID: Optional[_PSID] = None


def _bind_kernel32(kernel32: ctypes.WinDLL) -> None:
    """显式声明句柄 / 指针返回类型，避免 64 位下指针被截成 32 位 c_int。"""
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetLastError.restype = wintypes.DWORD
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.WriteFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]


def _bind_advapi(advapi: ctypes.WinDLL) -> None:
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.InitializeSecurityDescriptor.restype = wintypes.BOOL
    advapi.InitializeSecurityDescriptor.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    advapi.SetSecurityDescriptorOwner.restype = wintypes.BOOL
    advapi.SetSecurityDescriptorOwner.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL
    ]
    advapi.SetSecurityDescriptorDacl.restype = wintypes.BOOL
    advapi.SetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p, wintypes.BOOL
    ]
    advapi.SetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi.SetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p, wintypes.WORD, wintypes.WORD
    ]
    advapi.MakeSelfRelativeSD.restype = wintypes.BOOL
    advapi.MakeSelfRelativeSD.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)
    ]
    advapi.GetSecurityInfo.restype = wintypes.DWORD
    advapi.GetSecurityInfo.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(_PSID), ctypes.POINTER(_PSID),
        ctypes.POINTER(_PACL), ctypes.POINTER(_PACL),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.GetAclInformation.restype = wintypes.BOOL
    advapi.GetAclInformation.argtypes = [
        _PACL, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
    ]
    advapi.GetAce.restype = wintypes.BOOL
    advapi.GetAce.argtypes = [_PACL, wintypes.DWORD, ctypes.POINTER(_PACL)]
    advapi.InitializeAcl.restype = wintypes.BOOL
    advapi.InitializeAcl.argtypes = [_PACL, wintypes.DWORD, wintypes.DWORD]
    advapi.AddAccessAllowedAce.restype = wintypes.BOOL
    advapi.AddAccessAllowedAce.argtypes = [
        _PACL, wintypes.DWORD, wintypes.DWORD, _PSID
    ]
    advapi.EqualSid.restype = wintypes.BOOL
    advapi.EqualSid.argtypes = [_PSID, _PSID]
    advapi.CreateWellKnownSid.restype = wintypes.BOOL
    advapi.CreateWellKnownSid.argtypes = [
        wintypes.DWORD, _PSID, _PSID, ctypes.POINTER(wintypes.DWORD)
    ]
    advapi.SetSecurityInfo.restype = wintypes.DWORD
    advapi.SetSecurityInfo.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        _PSID, _PSID, _PACL, _PACL,
    ]


def _advapi32() -> ctypes.WinDLL:
    global _ADVAPI
    if _ADVAPI is None:
        _ADVAPI = ctypes.WinDLL("advapi32")
        _bind_advapi(_ADVAPI)
    return _ADVAPI


def _kernel32() -> ctypes.WinDLL:
    global _KERNEL32
    if _KERNEL32 is None:
        _KERNEL32 = ctypes.WinDLL("kernel32")
        _bind_kernel32(_KERNEL32)
    return _KERNEL32


def _check_status(status: wintypes.DWORD, what: str) -> None:
    if status != 0:
        raise WindowsAclError(f"{what}失败，WinError {status}；fail-closed")


# --------------------------------------------------------------------------- #
#  SID 工具
# --------------------------------------------------------------------------- #


def _current_process_sid() -> _PSID:
    """取当前进程令牌用户 SID；失败抛 :class:`WindowsAclError`。"""
    global _PROC_SID_BUF, _PROC_SID
    if _PROC_SID is not None:
        return _PROC_SID
    advapi = _advapi32()
    kernel32 = _kernel32()
    token = wintypes.HANDLE()
    ok = advapi.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY,
                                 ctypes.byref(token))
    if not ok:
        raise WindowsAclError("OpenProcessToken 失败；无法确认当前用户身份，fail-closed")
    try:
        needed = wintypes.DWORD(0)
        advapi.GetTokenInformation(token, TokenUser, None, 0, ctypes.byref(needed))
        _PROC_SID_BUF = (wintypes.BYTE * needed.value)()
        ok = advapi.GetTokenInformation(
            token, TokenUser, _PROC_SID_BUF, needed.value, ctypes.byref(needed)
        )
        if not ok:
            raise WindowsAclError("GetTokenInformation(TokenUser) 失败；身份不确定，fail-closed")
        user = ctypes.cast(_PROC_SID_BUF, ctypes.POINTER(_TOKEN_USER)).contents
        if not user.User:
            raise WindowsAclError("令牌用户 SID 为空；身份不确定，fail-closed")
        _PROC_SID = user.User
    finally:
        kernel32.CloseHandle(token)
    return _PROC_SID


def _well_known_admins_sid() -> _PSID:
    """取 BUILTIN\\Administrators SID；失败抛 :class:`WindowsAclError`。"""
    global _ADMINS_SID_BUF, _ADMINS_SID
    if _ADMINS_SID is not None:
        return _ADMINS_SID
    advapi = _advapi32()
    size = wintypes.DWORD(64)
    _ADMINS_SID_BUF = (wintypes.BYTE * size.value)()
    ok = advapi.CreateWellKnownSid(WinBuiltinAdministratorsSid, None, _ADMINS_SID_BUF,
                                   ctypes.byref(size))
    if not ok:
        raise WindowsAclError("CreateWellKnownSid(Administrators) 失败；fail-closed")
    _ADMINS_SID = ctypes.cast(_ADMINS_SID_BUF, _PSID)
    return _ADMINS_SID


def _sid_equal(a: _PSID, b: _PSID) -> bool:
    if not a or not b:
        return False
    return bool(_advapi32().EqualSid(a, b))


# --------------------------------------------------------------------------- #
#  受控 DACL / 安全描述符构造
# --------------------------------------------------------------------------- #


def _build_exclusive_acl() -> tuple[_PACL, ctypes.Array]:
    """构造仅含所有者 + Administrators、受控权限的 ACL。返回 (ACL 指针, 持有缓冲)。"""
    advapi = _advapi32()
    acl_size = 256
    acl_buf = (ctypes.c_ubyte * acl_size)()
    ok = advapi.InitializeAcl(acl_buf, acl_size, ACL_REVISION)
    if not ok:
        raise WindowsAclError("InitializeAcl 失败；fail-closed")

    current = _current_process_sid()
    admins = _well_known_admins_sid()
    for sid in (current, admins):
        ok = advapi.AddAccessAllowedAce(acl_buf, ACL_REVISION, _OWNER_GENERIC, sid)
        if not ok:
            raise WindowsAclError("AddAccessAllowedAce 失败；fail-closed")
    return ctypes.cast(acl_buf, _PACL), acl_buf


def _build_exclusive_sd() -> tuple[ctypes.Array, ctypes.Array]:
    """构造自相对受控 SD：所有者=当前用户，DACL=所有者+Admins，隔离继承。

    返回 (自相对 SD 缓冲, 绝对 SD 缓冲)，调用期间须保持引用不被 GC。
    """
    advapi = _advapi32()
    sd_buf = (wintypes.BYTE * 1024)()
    ok = advapi.InitializeSecurityDescriptor(sd_buf, 1)
    if not ok:
        raise WindowsAclError("InitializeSecurityDescriptor 失败；fail-closed")

    current = _current_process_sid()
    ok = advapi.SetSecurityDescriptorOwner(sd_buf, current, False)
    if not ok:
        raise WindowsAclError("SetSecurityDescriptorOwner 失败；fail-closed")

    acl_ptr, acl_buf = _build_exclusive_acl()
    ok = advapi.SetSecurityDescriptorDacl(sd_buf, True, acl_ptr, False)
    if not ok:
        raise WindowsAclError("SetSecurityDescriptorDacl 失败；fail-closed")

    ok = advapi.SetSecurityDescriptorControl(
        sd_buf, SE_DACL_PROTECTED, SE_DACL_PROTECTED
    )
    if not ok:
        raise WindowsAclError("SetSecurityDescriptorControl 失败；fail-closed")

    # 转自相对 SD，避免绝对指针在对象持久化时悬空。
    sr_len = wintypes.DWORD(0)
    advapi.MakeSelfRelativeSD(sd_buf, None, ctypes.byref(sr_len))
    if sr_len.value == 0:
        raise WindowsAclError("MakeSelfRelativeSD 取长度失败；fail-closed")
    sr_buf = (wintypes.BYTE * sr_len.value)()
    ok = advapi.MakeSelfRelativeSD(sd_buf, sr_buf, ctypes.byref(sr_len))
    if not ok:
        raise WindowsAclError("MakeSelfRelativeSD 失败；fail-closed")
    return sr_buf, sd_buf


# --------------------------------------------------------------------------- #
#  句柄 / 安全描述符读取
# --------------------------------------------------------------------------- #


def _open_existing(
    path: str, access: wintypes.DWORD = GENERIC_READ
) -> wintypes.HANDLE:
    handle = _kernel32().CreateFileW(
        ctypes.c_wchar_p(path),
        access,
        FILE_SHARE_RWX,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or handle is None:
        err = _kernel32().GetLastError()
        raise WindowsAclError(f"打开秘密文件失败，WinError {err}；fail-closed")
    return handle


def _read_sd_from_handle(
    handle: wintypes.HANDLE,
) -> tuple[_PSID, _PACL, ctypes.c_void_p]:
    """基于已打开的句柄读取所有者 SID 与 DACL。

    返回 (ownerSid, dacl, sd)；``sd`` 持有 ownerSid / dacl 的内存，调用方用完须由
    kernel32.LocalFree 释放。句柄本身不由本函数关闭（归属调用方）。
    """
    advapi = _advapi32()
    owner = _PSID()
    dacl = _PACL()
    sd = ctypes.c_void_p()
    status = advapi.GetSecurityInfo(
        handle,
        SE_FILE_OBJECT,
        OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(sd),
    )
    _check_status(status, "GetSecurityInfo")
    return owner, dacl, sd


def _get_security_descriptor(
    path: str, access: wintypes.DWORD = GENERIC_READ,
) -> tuple[_PSID, _PACL, ctypes.c_void_p, wintypes.HANDLE]:
    """按路径打开文件读取所有者 SID 与 DACL；返回 (ownerSid, dacl, sd, handle)。

    ``sd`` 持有 ownerSid / dacl 的内存，调用方用完须由 kernel32.LocalFree 释放。
    """
    advapi = _advapi32()
    handle = _open_existing(path, access)
    try:
        owner, dacl, sd = _read_sd_from_handle(handle)
    except WindowsAclError:
        _kernel32().CloseHandle(handle)
        raise
    return owner, dacl, sd, handle


def _dacl_is_protected(sd: ctypes.c_void_p) -> bool:
    advapi = _advapi32()
    control = wintypes.WORD(0)
    revision = wintypes.DWORD(0)
    ok = advapi.GetSecurityDescriptorControl(
        sd, ctypes.byref(control), ctypes.byref(revision)
    )
    if not ok:
        err = _kernel32().GetLastError()
        raise WindowsAclError(f"GetSecurityDescriptorControl 失败，WinError {err}；fail-closed")
    return bool(control.value & SE_DACL_PROTECTED)


def _iter_allowed_aces(dacl: _PACL) -> list[tuple[wintypes.DWORD, _PSID]]:
    """枚举 DACL 中允许型 ACE，返回 (mask, sid)。无法枚举 / 结构异常抛错。"""
    advapi = _advapi32()
    size_info = _ACL_SIZE_INFORMATION(0, 0)
    ok = advapi.GetAclInformation(
        dacl,
        ctypes.byref(size_info),
        ctypes.sizeof(_ACL_SIZE_INFORMATION),
        _ACL_SIZE_INFO,
    )
    if not ok:
        raise WindowsAclError("GetAclInformation 失败；无法枚举 ACE，fail-closed")

    allowed: list[tuple[wintypes.DWORD, _PSID]] = []
    for index in range(size_info.AceCount):
        ace_ptr = _PACL()
        ok = advapi.GetAce(dacl, index, ctypes.byref(ace_ptr))
        if not ok:
            raise WindowsAclError(f"GetAce({index}) 失败；ACE 结构异常，fail-closed")
        ace = ctypes.cast(ace_ptr, ctypes.POINTER(_ACCESS_ACE)).contents
        if ace.Header.AceType == ACCESS_ALLOWED_ACE_TYPE:
            sid = ctypes.c_void_p(ace_ptr.value + _ACE_SID_OFFSET)
            allowed.append((ace.Mask, sid))
        elif ace.Header.AceType == ACCESS_DENIED_ACE_TYPE:
            continue  # 拒绝型 ACE 不构成放行
        else:
            raise WindowsAclError(
                f"ACE 类型 {ace.Header.AceType} 不在允许 / 拒绝之列；结构异常，fail-closed"
            )
    return allowed


# --------------------------------------------------------------------------- #
#  对外判定
# --------------------------------------------------------------------------- #


def _assert_exclusive_on_handle(
    handle: wintypes.HANDLE, *, current_sid: Optional[_PSID] = None
) -> None:
    """基于已打开的句柄校验"当前用户 + Administrators 独占"边界。

    句柄归属调用方，本函数不关闭；判定失败 / 身份不确定 / 结构异常抛
    :class:`WindowsAclError`。``current_sid`` 仅供测试接缝注入身份比对。
    """
    if current_sid is None:
        current_sid = _current_process_sid()
    admins = _well_known_admins_sid()

    owner, dacl, sd = _read_sd_from_handle(handle)
    try:
        if not owner:
            raise WindowsAclError("文件所有者 SID 为空；身份不确定，fail-closed")
        if not _sid_equal(owner, current_sid):
            raise WindowsAclError("文件所有者与当前用户不一致；身份不确定，fail-closed")

        if not _dacl_is_protected(sd):
            raise WindowsAclError("DACL 未隔离继承（父目录 ACE 可能被继承）；fail-closed")

        if not dacl:
            raise WindowsAclError("DACL 为空（自由访问）；fail-closed")

        for mask, sid in _iter_allowed_aces(dacl):
            if _sid_equal(sid, current_sid) or _sid_equal(sid, admins):
                if mask & _FORBIDDEN_MASK:
                    raise WindowsAclError(
                        "允许主体持有删除 / 改权限 / 改所有权位；fail-closed"
                    )
                continue
            if mask & _ACCESS_MASK:
                raise WindowsAclError(
                    "非允许主体持有访问权限（Users / Everyone / 其他）；fail-closed"
                )
    finally:
        _kernel32().LocalFree(sd)


def assert_windows_owner_exclusive_acl(
    path: str, *, current_sid: Optional[_PSID] = None
) -> None:
    """校验秘密文件 DACL 满足"当前用户 + Administrators 独占"边界（按路径打开）。

    不满足、身份不确定、读不到 ACL 或结构异常时抛 :class:`WindowsAclError`；
    通过则正常返回。``current_sid`` 仅供测试接缝注入身份比对，生产调用留空。
    """
    handle = _open_existing(path)
    try:
        _assert_exclusive_on_handle(handle, current_sid=current_sid)
    finally:
        _kernel32().CloseHandle(handle)


# --------------------------------------------------------------------------- #
#  创建时受控落地 + 建后收紧兜底
# --------------------------------------------------------------------------- #


def open_exclusive_secret_file(path: str) -> wintypes.HANDLE:
    """创建独占秘密文件：创建时即经 SECURITY_ATTRIBUTES 携带受控 SD/DACL。

    返回已打开的句柄（访问权限含读 / 写 / ``WRITE_DAC``，供后续收紧兜底）。
    身份无法确认、受控 SD 构造失败或创建失败时抛 :class:`WindowsAclError`，
    不留下半成品。
    """
    advapi = _advapi32()
    kernel32 = _kernel32()

    sr_buf, _sd_buf = _build_exclusive_sd()
    sa = _SECURITY_ATTRIBUTES(
        ctypes.sizeof(_SECURITY_ATTRIBUTES),
        ctypes.cast(sr_buf, ctypes.c_void_p),
        False,
    )
    handle = kernel32.CreateFileW(
        ctypes.c_wchar_p(path),
        GENERIC_READ | GENERIC_WRITE | WRITE_DAC,
        FILE_SHARE_NONE,
        ctypes.byref(sa),
        CREATE_NEW,
        0,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or handle is None:
        err = kernel32.GetLastError()
        raise WindowsAclError(f"创建秘密文件失败，WinError {err}；fail-closed")
    # 保持 SD 缓冲生命周期与句柄一致：挂到句柄对象上由调用方关闭时释放引用。
    # （sr_buf / _sd_buf 为局部数组，CreateFileW 返回后内核已持久化 SD，引用仍在栈帧内。）
    return handle


def write_secret_file(handle: wintypes.HANDLE, data: bytes) -> None:
    """把字节写入秘密文件句柄；写入失败抛 :class:`WindowsAclError`。"""
    kernel32 = _kernel32()
    if not data:
        return
    written = wintypes.DWORD(0)
    ok = kernel32.WriteFile(
        handle, data, len(data), ctypes.byref(written), None
    )
    if not ok or written.value != len(data):
        err = kernel32.GetLastError()
        raise WindowsAclError(f"秘密文件写入不完整，WinError {err}；fail-closed")


def close_secret_file(handle: wintypes.HANDLE) -> None:
    if handle:
        _kernel32().CloseHandle(handle)


def _restrict_on_handle(handle: wintypes.HANDLE) -> None:
    """基于已打开的句柄把 DACL 重置为受保护的独占边界（收紧兜底）。

    移除继承 ACE 与其他主体 ACE；失败抛 :class:`WindowsAclError`。句柄须已持有
    ``WRITE_DAC``，否则改 DACL 会被拒绝。句柄归属调用方，本函数不关闭。
    """
    advapi = _advapi32()
    owner, _dacl, sd = _read_sd_from_handle(handle)
    try:
        if not owner:
            raise WindowsAclError("文件所有者 SID 为空；无法收紧 ACL，fail-closed")

        acl_ptr, _acl_buf = _build_exclusive_acl()
        status = advapi.SetSecurityInfo(
            handle,
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
            owner,
            None,
            acl_ptr,
            None,
        )
        _check_status(status, "SetSecurityInfo")
    finally:
        _kernel32().LocalFree(sd)


def restrict_windows_owner_exclusive_acl(path: str) -> None:
    """建后收紧兜底：按路径打开文件，重置 DACL 为受保护的独占边界。

    移除继承 ACE 与其他主体 ACE；失败抛 :class:`WindowsAclError`。
    """
    handle = _open_existing(path, WRITE_DAC | GENERIC_READ)
    try:
        _restrict_on_handle(handle)
    finally:
        _kernel32().CloseHandle(handle)


def verify_or_restrict_exclusive_acl_handle(handle: wintypes.HANDLE) -> None:
    """在创建句柄存活期内复核受控边界；不满足则走句柄上的收紧兜底，再二次复核。

    复用创建句柄完成 ACL 操作，避免 close 后按路径重开造成的 TOCTOU。
    复核 / 收紧 / 二次复核任一环节失败抛 :class:`WindowsAclError`（fail-closed）。
    句柄归属调用方，本函数不关闭。
    """
    try:
        _assert_exclusive_on_handle(handle)
        return
    except WindowsAclError:
        _restrict_on_handle(handle)
        _assert_exclusive_on_handle(handle)


def verify_or_restrict_exclusive_acl(path: str) -> None:
    """按路径复核受控边界；不满足则走建后收紧兜底，收紧后二次复核。"""
    try:
        assert_windows_owner_exclusive_acl(path)
        return
    except WindowsAclError:
        restrict_windows_owner_exclusive_acl(path)
        assert_windows_owner_exclusive_acl(path)


def discard_partial_file(path: str) -> None:
    """清除创建 / 收紧过程中断留下的半成品秘密文件（best-effort，不抛错掩盖原始异常）。"""
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
#  测试夹具辅助（**仅 tests/ 构造 ACL 反例使用，生产装配路径不调用**）
# --------------------------------------------------------------------------- #

#: CreateWellKnownSid 类型：Everyone / 内置 Users / 本地 System。
WinWorldSid = 1
WinBuiltinUsersSid = 27
WinLocalSystemSid = 10

_WK_SID_CACHE: dict[int, ctypes.Array] = {}


def well_known_sid(kind: int) -> _PSID:
    """取 well-known SID（测试夹具）；失败抛 :class:`WindowsAclError`。"""
    if kind in _WK_SID_CACHE:
        return ctypes.cast(_WK_SID_CACHE[kind], _PSID)
    advapi = _advapi32()
    size = wintypes.DWORD(64)
    buf = (wintypes.BYTE * size.value)()
    ok = advapi.CreateWellKnownSid(kind, None, buf, ctypes.byref(size))
    if not ok:
        raise WindowsAclError(f"CreateWellKnownSid({kind}) 失败；fail-closed")
    _WK_SID_CACHE[kind] = buf
    return ctypes.cast(buf, _PSID)


def add_well_known_allowed_ace(path: str, kind: int, mask: wintypes.DWORD) -> None:
    """复制现有显式 ACE，再给指定 well-known 主体追加一条允许 ACE（测试反例）。"""
    advapi = _advapi32()
    handle = _kernel32().CreateFileW(
        ctypes.c_wchar_p(path), WRITE_DAC | GENERIC_READ,
        FILE_SHARE_RWX,
        None, OPEN_EXISTING, 0, None,
    )
    if handle == INVALID_HANDLE_VALUE or handle is None:
        raise WindowsAclError("打开文件（WRITE_DAC|READ）失败；fail-closed")
    try:
        owner = _PSID()
        dacl = _PACL()
        sd = ctypes.c_void_p()
        status = advapi.GetSecurityInfo(
            handle, SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(sd),
        )
        _check_status(status, "GetSecurityInfo")
        try:
            acl_buf = (ctypes.c_ubyte * 256)()
            if not advapi.InitializeAcl(acl_buf, 256, ACL_REVISION):
                raise WindowsAclError("InitializeAcl 失败；fail-closed")
            for ace_mask, ace_sid in _iter_allowed_aces(dacl):
                if not advapi.AddAccessAllowedAce(acl_buf, ACL_REVISION, ace_mask, ace_sid):
                    raise WindowsAclError("复制原 ACE 失败；fail-closed")
            extra = well_known_sid(kind)
            if not advapi.AddAccessAllowedAce(acl_buf, ACL_REVISION, mask, extra):
                raise WindowsAclError("追加反例 ACE 失败；fail-closed")
            status = advapi.SetSecurityInfo(
                handle, SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                owner, None, acl_buf, None,
            )
            _check_status(status, "SetSecurityInfo")
        finally:
            _kernel32().LocalFree(sd)
    finally:
        _kernel32().CloseHandle(handle)


def unprotect_dacl(path: str) -> None:
    """解除 DACL 继承保护，允许父目录 ACE 继承下来（测试反例）。"""
    advapi = _advapi32()
    handle = _kernel32().CreateFileW(
        ctypes.c_wchar_p(path), WRITE_DAC | GENERIC_READ,
        FILE_SHARE_RWX,
        None, OPEN_EXISTING, 0, None,
    )
    if handle == INVALID_HANDLE_VALUE or handle is None:
        raise WindowsAclError("打开文件（WRITE_DAC|READ）失败；fail-closed")
    try:
        owner = _PSID()
        dacl = _PACL()
        sd = ctypes.c_void_p()
        status = advapi.GetSecurityInfo(
            handle, SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner), None,
            ctypes.byref(dacl), None, ctypes.byref(sd),
        )
        _check_status(status, "GetSecurityInfo")
        try:
            status = advapi.SetSecurityInfo(
                handle, SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | UNPROTECTED_DACL_SECURITY_INFORMATION,
                owner, None, dacl, None,
            )
            _check_status(status, "SetSecurityInfo")
        finally:
            _kernel32().LocalFree(sd)
    finally:
        _kernel32().CloseHandle(handle)
