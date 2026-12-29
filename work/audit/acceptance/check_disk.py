"""WAMX 0.9.14, Windows 2025 supplemental storage checks. No receipt writes.
Run with the candidate venv, httpx and ffmpeg/ffprobe installed:
  python -B -u check_disk_v3.py --repo <clean candidate git checkout> --out <new RUNNER_TEMP directory>
0 = probes completed; 2 = unavailable environment / incomplete; 1 = assertion or unexpected failure.
A VM or VHD does not establish physical device unplug. This tool does not approve a release.

VHD safety: diskpart only creates a new, detached fixed VHD file. Python writes a FAT32
fixture to that file. No device number, partition, existing volume or drive letter is
modified with a disk management command. Mount and dismount address only that new file.
"""
import argparse
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess as sp
import sys
import tempfile
import time
import traceback
import uuid

HEAD = "1ee4de087afff27b0103e8d40abfb3a14258eda7"
MIB = 1 << 20
MAX_VHD = 96 * MIB
START = 2048
HEADROOM = 2 * MIB
SECTOR = 512
STORAGE_LIMIT = "Hosted filesystem and disposable VHD only. No independent evidence of physical-device hot removal."
class Unsupported(Exception):
    pass

def require(ok, message):
    if not ok:
        raise AssertionError(message)

def feasible(ok, message):
    if not ok:
        raise Unsupported(message)

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def plain(p):
    st = p.lstat()
    return not (stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400)

def file_identity(p):
    st = p.lstat()
    require(plain(p) and stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_ino, "Not a private regular file")
    return st.st_dev, st.st_ino, st.st_size

def write_fixture(f, label, serial):
    """Populate only the file body of the new detached image. Do not overwrite its footer."""
    require(len(label) == 11 and re.fullmatch(rb"WM[0-9A-F]{9}", label), "invalid volume label")
    total = (MAX_VHD - HEADROOM) // SECTOR - START
    spc, reserved = 2, 32
    fatsz = math.ceil((total-reserved+2*spc)/(128*spc+2))
    clusters = (total-reserved-2*fatsz)//spc
    require(65525 < clusters < fatsz*128-2, "FAT32 fixture geometry")
    # LBA FAT32 partition and NT-style MBR signature on the image file, never a device.
    mbr = bytearray(SECTOR)
    struct.pack_into("<I",mbr,440,serial)
    def chs(n):
        cyl,r=divmod(n,255*63)
        head,sector=divmod(r,63)
        return bytes((head,sector+1+((cyl>>2)&0xc0),cyl&255))
    struct.pack_into("<B3sB3sII",mbr,446,0,chs(START),12,chs(START+total-1),START,total)
    mbr[510:]=b"\x55\xaa"
    f.seek(0)
    f.write(mbr)
    boot=bytearray(SECTOR)
    boot[:11]=b"\xeb\x58\x90MSWIN4.1"
    struct.pack_into("<HBHBHHBHHHII",boot,11,512,spc,reserved,2,0,0,248,0,63,255,START,total)
    struct.pack_into("<IHHIHH",boot,36,fatsz,0,0,2,1,6)
    struct.pack_into("<BBBI11s8s",boot,64,128,0,0x29,serial,label,b"FAT32   ")
    boot[510:]=b"\x55\xaa"
    info=bytearray(SECTOR)
    struct.pack_into("<I",info,0,0x41615252)
    struct.pack_into("<III",info,484,0x61417272,clusters-1,3)
    info[510:]=b"\x55\xaa"
    for offset in (0,6):
        f.seek((START+offset)*SECTOR)
        f.write(boot)
        f.write(info)
        f.write(bytes(510)+b"\x55\xaa")
    for copy in (0,1):
        f.seek((START+reserved+copy*fatsz)*SECTOR)
        f.write(struct.pack("<III",0x0ffffff8,0xffffffff,0x0fffffff))
    f.seek((START+reserved+2*fatsz)*SECTOR)
    entry=bytearray(32)
    entry[:12]=label+b"\x08"
    struct.pack_into("<H",entry,24,0x21)
    f.write(entry)
    f.flush()
    os.fsync(f.fileno())
    return total*SECTOR

PS_BASE = r"""
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
function Emit-Probe($Value) { Write-Output ('WAMX_JSON=' + ($Value | ConvertTo-Json -Depth 5 -Compress)) }
"""
PS_HOST = r"""
$os=Get-CimInstance -ClassName Win32_ComputerSystem
$drive = [char]$env:WAMX_PROBE_DRIVE
$p=Get-Partition -DriveLetter $drive
$d=Get-Disk -Partition $p
$v=Get-Volume -DriveLetter $drive
$devices=@(Get-PhysicalDisk | Where-Object { [string]$_.DeviceId -eq [string]$d.Number -and $_.Size -eq $d.Size } |
  ForEach-Object { [ordered]@{friendly_name=[string]$_.FriendlyName;media_type=[string]$_.MediaType;bus=[string]$_.BusType;size=[int64]$_.Size;number=[int]$_.DeviceId} })
Emit-Probe ([ordered]@{drive=[string]$drive;disk_number=[int]$d.Number;devices=$devices;computer_model=[string]$os.Model;manufacturer=[string]$os.Manufacturer;
    hypervisor=[bool]$os.HypervisorPresent;partition_style=[string]$d.PartitionStyle;
    bus=[string]$d.BusType;drive_model=[string]$d.Model;device_type=[string]$v.DriveType;
    filesystem=[string]$v.FileSystem;is_system=[bool]$d.IsSystem;size=[int64]$d.Size;
    is_boot=[bool]$d.IsBoot;is_read_only=[bool]$d.IsReadOnly})
"""
PS_ACL_PATH = r"""
$dir=$env:WAMX_PROBE_DIR
$anchor=[IO.Directory]::GetParent($dir)
$work=Get-Item -LiteralPath $anchor.Parent.FullName
if ([IO.Path]::GetFileName($dir) -ne 'acl-home' -or $anchor.Name -ne 'acl-fixture' -or
    !$work.PSIsContainer -or $work.Name -notmatch '^wm-[0-9a-f]{32}$' -or
    ($work.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    $work.Parent.FullName -ne (Get-Item -LiteralPath $env:RUNNER_TEMP).FullName) { throw 'ACL scope rejected' }
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
"""
PS_CREATE = PS_ACL_PATH + r"""
# A new protected anchor supplies a predictable inherited ACL to its NEW child.
# Never change the runner temp root, session root, or any pre-existing directory.
if (Test-Path -LiteralPath $anchor.FullName) { throw 'Existing fixture rejected' }
$security=[Security.AccessControl.DirectorySecurity]::new()
$security.SetAccessRuleProtection($true,$false)
$grant=[Security.AccessControl.FileSystemAccessRule]::new($sid,
    [Security.AccessControl.FileSystemRights]::FullControl,
    [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit',
    [Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow)
$security.AddAccessRule($grant)
$anchor.Create($security)
$anchor.Refresh()
if (!$anchor.Exists -or ($anchor.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (Test-Path -LiteralPath $dir)) { throw 'Unexpected fixture' }
$created=[IO.Directory]::CreateDirectory($dir)
Emit-Probe @{created=($created.FullName -eq $dir)}
"""
PS_OPEN_ACL = PS_ACL_PATH + r"""
$item=Get-Item -LiteralPath $dir
if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    ($item.Parent.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'ACL target rejected' }
$part=[Security.AccessControl.AccessControlSections]'Access,Owner,Group'
$acl=[IO.Directory]::GetAccessControl($dir,$part)
$deny=[Security.AccessControl.FileSystemAccessRule]::new($sid,[Security.AccessControl.FileSystemRights]'CreateDirectories,CreateFiles',[Security.AccessControl.AccessControlType]::Deny)
$denies=@()
$explicitCount=0
$inheritedCount=0
foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
    if ($rule.IsInherited) { $inheritedCount++; continue }
    $explicitCount++
    if ($rule.IdentityReference.Value -eq $sid.Value -and $rule.AccessControlType -eq $deny.AccessControlType) {
        $denies += $rule
    }
}
"""
PS_SAVE = PS_OPEN_ACL + r"""
$bytes=$acl.GetSecurityDescriptorBinaryForm()
$raw=[Security.AccessControl.RawSecurityDescriptor]::new($bytes,0)
$dacl=$raw.DiscretionaryAcl
if ($null -eq $dacl -or !$raw.Owner -or !$raw.Group) { throw 'Incomplete directory security descriptor' }
$buf=[byte[]]::new($dacl.BinaryLength)
$dacl.GetBinaryForm($buf,0)
Emit-Probe ([ordered]@{owner=$raw.Owner.Value;group=$raw.Group.Value;
    flags=[int]$raw.ControlFlags;dacl=[Convert]::ToBase64String($buf);
    protected=[bool]$acl.AreAccessRulesProtected;canonical=[bool]$acl.AreAccessRulesCanonical;
    explicit=$explicitCount;inherited=$inheritedCount;denies=[int]$denies.Count;
    count=[int]$dacl.Count;sddl=$acl.GetSecurityDescriptorSddlForm($part)})
"""
PS_ACL = PS_OPEN_ACL + r"""
if ($denies.Count -ne 0) { throw 'Conflicting pre-existing deny, refusing to merge' }
$acl.AddAccessRule($deny)
[IO.Directory]::SetAccessControl($dir,$acl)
Emit-Probe @{updated=$true}
"""
PS_RESTORE = PS_OPEN_ACL + r"""
# Only our exact one deny can be removed. All unrelated explicit and inherited ACEs are preserved.
if ($denies.Count -eq 1) {
    $ace=$denies[0]
    if ($ace.IdentityReference.Value -ne $sid.Value -or $ace.IsInherited -or
        $ace.AccessControlType -ne $deny.AccessControlType -or $ace.FileSystemRights -ne $deny.FileSystemRights -or
        $ace.InheritanceFlags -ne $deny.InheritanceFlags -or $ace.PropagationFlags -ne $deny.PropagationFlags) {
        throw 'Unexpected explicit access rule; refusing to modify'
    }
    $acl.RemoveAccessRuleSpecific($deny)
    [IO.Directory]::SetAccessControl($dir,$acl)
} elseif ($denies.Count -ne 0) {
    throw 'Unexpected access rules; refusing to modify'
}
Emit-Probe @{removed=[int]$denies.Count}
"""
PS_MOUNT = r"""
$file=$env:WAMX_PROBE_IMAGE
$img=Mount-DiskImage -ImagePath $file -StorageType VHD -Access ReadWrite -PassThru -Confirm:$false
for ($n=0;$n -lt 40;$n++) {
    Start-Sleep -Milliseconds 500
    $img=Get-DiskImage -ImagePath $file
    if (!$img.Attached -or !$img.DevicePath) { continue }
    if ($img.ImagePath -ne $file -or $null -eq $img.Number) { throw 'Image identity mismatch' }
    $disk=Get-Disk -Number $img.Number -ErrorAction SilentlyContinue
    if (!$disk) { continue }
    if ($disk.IsBoot -or $disk.IsSystem -or $disk.Size -lt 98566144 -or $disk.Size -gt 100663296) { throw 'Not the disposable disk' }
    $partitions=@(Get-Partition -DiskNumber $img.Number -ErrorAction SilentlyContinue | Where-Object { $_.Offset -eq 1048576 -and $_.Size -eq 97517568 })
    if ($partitions.Count -ne 1) { continue }
    $letter=[string]$partitions[0].DriveLetter
    if ($letter -notmatch "^[A-Z]$") { continue }
    $v=Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue
    if (!$v -or $v.FileSystem -ne 'FAT32' -or $v.FileSystemLabel -ne $env:WAMX_PROBE_LABEL) { continue }
    Emit-Probe @{letter=$letter;label=$v.FileSystemLabel;filesystem=$v.FileSystem;
        bus=[string]$disk.BusType;size=[int64]$disk.Size;partition_size=[int64]$partitions[0].Size;
        attached=[bool]$img.Attached}
    exit 0
}
throw 'No automounted matching FAT32 image with a fresh drive letter'
"""
PS_DETACH = r"""
$file=$env:WAMX_PROBE_IMAGE
$img=Get-DiskImage -ImagePath $file
if ($img.ImagePath -ne $file) { throw 'Image identity mismatch' }
if ($img.Attached) { Dismount-DiskImage -ImagePath $file -Confirm:$false }
for ($n=0;$n -lt 30;$n++) {
    Start-Sleep -Milliseconds 250
    if (!(Get-DiskImage -ImagePath $file).Attached) { Emit-Probe @{detached=$true};exit 0 }
}
throw 'Detached image state not confirmed'
"""
def ps(code, **variables):
    import base64
    cmd=base64.b64encode((PS_BASE+code).encode("utf-16le")).decode("ascii")
    powershell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    env=dict(os.environ,**{f"WAMX_PROBE_{k}":str(v) for k,v in variables.items()})
    try:
        p=sp.run([powershell,"-NoLogo","-NonInteractive","-NoProfile","-EncodedCommand",cmd],
                 env=env,capture_output=True,encoding="utf-8",errors="replace",timeout=80)
    except sp.TimeoutExpired:
        raise Unsupported("PowerShell storage operation timed out") from None
    lines=[line.split("=",1)[1] for line in p.stdout.splitlines() if line.startswith("WAMX_JSON=")]
    if p.returncode or len(lines)!=1:
        raise Unsupported(f"Windows storage API exit={p.returncode}: {p.stderr[:1100]}")
    return json.loads(lines[0])


def get_volume(root):
    # Independent check via Windows volume label, serial and filesystem. No writes.
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    label,fs=ctypes.create_unicode_buffer(64),ctypes.create_unicode_buffer(32)
    serial=ctypes.c_ulong()
    if not kernel.GetVolumeInformationW(str(root),label,len(label),ctypes.byref(serial),None,None,fs,len(fs)):
        raise ctypes.WinError(ctypes.get_last_error())
    return label.value,serial.value,fs.value

def create_image(path,label,serial):
    feasible(not path.exists() and re.fullmatch(r"[A-Za-z]:\\[a-zA-Z0-9 ._\\-]+\.vhd",str(path))
             and len(str(path))<210,"VHD needs a new short local runner path")
    feasible(shutil.disk_usage(path.parent).free>640*MIB,"Not enough runner free space for 96 MiB VHD")
    # Only the new file is created. No select, attach, partition, format, clean or assign command.
    job=path.parent/"create.txt"
    with job.open("xb") as script:
        script.write(f'create vdisk file="{path}" maximum=96 type=fixed\r\nexit\r\n'.encode("ascii"))
    diskpart=Path(os.environ["SystemRoot"])/"System32/diskpart.exe"
    try:
        proc=sp.run([diskpart,"/s",job],capture_output=True,timeout=120)
    except sp.TimeoutExpired:
        raise Unsupported("VHD file creation timed out") from None
    feasible(proc.returncode==0 and path.is_file(),f"Cannot create private file: diskpart exit {proc.returncode} {(proc.stdout+proc.stderr)[-800:]!r}")
    identity=file_identity(path)
    feasible(MAX_VHD-HEADROOM<=identity[2]-512<=MAX_VHD,"Unexpected fixed VHD size")
    with path.open("r+b") as f:
        f.seek(-512,os.SEEK_END)
        footer=f.read(512)
        feasible(footer[:8]==b"conectix" and int.from_bytes(footer[60:64],"big")==2,"Not an expected fixed VHD")
        feasible(int.from_bytes(footer[48:56],"big")==identity[2]-512,"VHD footer and size mismatch")
        require(write_fixture(f,label.encode("ascii"),serial)==93*MIB,"Unexpected FAT length")
        f.seek(-512,os.SEEK_END)
        require(f.read(512)==footer,"VHD footer changed")
    require(file_identity(path)==identity,"Private file changed")
    return identity

def setup_repo(repo):
    def git(*args):
        return sp.check_output(["git","-C",str(repo),*args],text=True).strip()
    require(git("rev-parse","HEAD")==HEAD,"Candidate SHA mismatch")
    require(not git("status","--porcelain","--untracked-files=no"),"Tracked changes in source checkout")
    for name in ["backend/qcmix/api.py","work/audit/verify_clip_export.py"]:
        p=repo/name
        require(p.resolve().is_relative_to(repo) and plain(p),"Unexpected source path")
    return {"head":HEAD,"tree":git("rev-parse","HEAD^{tree}")}

def prepare_paths(repo,tmp):
    # Use no installed project, no API tokens, and no persistent app state.
    for k in list(os.environ):
        if k.startswith(("WAMX_","QCMIX_")) and k!="QCMIX_FFMPEG_DIR":
            os.environ.pop(k)
    home=tmp/"isolated-home"
    home.mkdir()
    data=tmp/"data"
    os.environ.update(HOME=str(home),USERPROFILE=str(home),HF_HUB_OFFLINE="1",
        WAMX_UPDATE_DISABLE="1",WAMX_JY_SESSION="",QCMIX_DATA_ROOT=str(data),
        WAMX_DATA_ROOT=str(data),QCMIX_OUTPUT_DIR=str(data/"output"),
        QCMIX_LIBRARY_DIR=str(data/"library"),TMP=str(tmp),TEMP=str(tmp),TMPDIR=str(tmp))
    sys.dont_write_bytecode=True
    tempfile.tempdir=str(tmp)
    sys.path[0:0]=[str(repo/"backend"),str(repo/"work/audit")]


def acl_summary(snapshot):
    # No user SID or raw Windows SDDL in logs. The DACL hash covers its binary header
    # and every ACE byte, including SID, allow/deny, mask, order and inheritance flags.
    import base64
    dacl=base64.b64decode(snapshot["dacl"],validate=True)
    require(len(dacl)>=8 and int.from_bytes(dacl[2:4],"little")==len(dacl)
            and int.from_bytes(dacl[4:6],"little")==snapshot["count"],"Invalid DACL capture")
    return dict(dacl_sha256=hashlib.sha256(dacl).hexdigest(),
                sddl_sha256=hashlib.sha256(snapshot["sddl"].encode()).hexdigest(),
                flags=snapshot["flags"],protected=snapshot["protected"],canonical=snapshot["canonical"],
                explicit=snapshot["explicit"],inherited=snapshot["inherited"],denies=snapshot["denies"],count=snapshot["count"])

def compare_acl(before,after):
    # SE_DACL_AUTO_INHERITED (0x0400) records automatic inheritance processing.
    # It does not enable/disable inheritance. All ACEs, inheritance protection and
    # other descriptor flags must match. Preserve both full snapshots' digests.
    changed_flags=before["flags"] ^ after["flags"]
    same={k:before[k]==after[k] for k in ("owner","group","dacl","protected","canonical","explicit","inherited","denies","count")}
    same["access_flags"]=(changed_flags & ~0x0400)==0
    return dict(before=acl_summary(before),after=acl_summary(after),
                same_sddl=before["sddl"]==after["sddl"],changed_flags=changed_flags,
                identical=same,permissions_equivalent=all(same.values()))

def verify_acl(api,parent,log):
    # WAMX output settings must reject creating a missing child under an ACL-protected directory.
    require(parent.name=="acl-home" and parent.parent.name=="acl-fixture" and
            not os.path.lexists(parent.parent) and not os.path.lexists(parent),"Require a new private ACL fixture")
    feasible(ps(PS_CREATE,DIR=parent)["created"],"Could not create isolated ACL fixture")
    require(plain(parent.parent) and plain(parent) and not any(parent.iterdir()),"ACL must apply to a new empty directory")
    child=parent/"destination"
    original=api.get("/api/settings/output").json()["data"]
    def put():
        return api.put("/api/settings/output",json={"path":str(child)})
    identity=parent.lstat()
    saved=ps(PS_SAVE,DIR=parent)
    log("acl_baseline",**acl_summary(saved))
    feasible(saved["canonical"] and saved["denies"]==0 and saved["inherited"]>0
             and saved["inherited"]+saved["explicit"]==saved["count"],
             "Require canonical inherited fixture without conflicting denial")
    repeated=ps(PS_SAVE,DIR=parent)
    feasible(saved==repeated,"Unstable baseline security descriptor")
    try:
        feasible(ps(PS_ACL,DIR=parent)["updated"],"Unable to set private test ACL")
        active=ps(PS_SAVE,DIR=parent)
        log("acl_applied",**acl_summary(active))
        feasible(active["explicit"]==saved["explicit"]+1 and active["denies"]==1 and
                 active["inherited"]==saved["inherited"] and active["count"]==saved["count"]+1
                 and active["dacl"]!=saved["dacl"],"Deny ACL not applied")
        try:
            (parent/"probe").mkdir()
        except PermissionError as e:
            require(e.winerror==5,"Unexpected OS denial")
            code=e.winerror
        else:
            raise Unsupported("Runner bypassed the directory creation ACL")
        response=put()
        require(response.status_code==400 and "目录不可写" in response.json().get("detail",""),"Output settings must reject actual denied creation: "+response.text[:250])
        require(not child.exists() and not any(parent.iterdir()),"Unexpected file left by rejected write")
        require(api.get("/api/settings/output").json()["data"]==original,"Settings changed after ACL rejection")
        log("acl_denied",winerror=code,status=response.status_code,reason=response.json()["detail"],setting_preserved=True,empty=True)
    finally:
        require(plain(parent.parent) and plain(parent) and os.path.samestat(identity,parent.lstat()),"ACL directory changed")
        removed=ps(PS_RESTORE,DIR=parent)["removed"]
        restored=ps(PS_SAVE,DIR=parent)
        comparison=compare_acl(saved,restored)
        log("acl_comparison",removed_explicit_rules=removed,**comparison)
        feasible(comparison["permissions_equivalent"],"Directory owner, group, DACL or inheritance changed")
        feasible(removed==1,"Expected one explicit temporary deny rule to be removed")
    response=put()
    require(response.status_code==200 and child.is_dir() and not any(child.iterdir()),"Retry after ACL restore failed")
    require(Path(api.get("/api/settings/output").json()["data"]["path"]).samefile(child),"Recovery output path mismatch")
    require(api.put("/api/settings/output",json={"path":original["path"]}).status_code==200,"Restore output setting")
    require(api.get("/api/settings/output").json()["data"]==original,"Original output setting after ACL retry")
    log("acl_restored",same_dacl=True,write_retry=response.status_code,empty=True)
    return child

def check_storage(api,mid,original,sha,log):
    from verify_clip_export import preview,run
    from qcmix import utils
    def decode(path):
        require(plain(path) and digest(original)==sha,"Source or output identity changed")
        probe=utils.probe(path)
        require({st["codec_type"] for st in probe["streams"]}=={"video","audio"} and
                abs(float(probe["format"]["duration"])-3.33)<.10,"Output streams or duration")
        sp.run([utils.ffmpeg(),"-nostdin","-xerror","-v","error","-i",str(path),"-f","null","-"],check=True,timeout=90)
        return dict(sha256=digest(path),bytes=path.stat().st_size,duration=probe["format"]["duration"])
    def good(folder,name):
        proof=preview(api,mid,folder,name)
        require(proof["enough"],"Expected usable disk space")
        result=run(api,proof)
        media=Path(result["path"])
        require(media.parent.samefile(folder) and media.name==name+".mp4","Unexpected export target")
        require(not list(folder.glob(".wamx-*.part")),"Export residue")
        log(name,decoded=decode(media),source_sha256=sha,free_before=proof["free"])
        return media
    return good

def virtual(api,mid,work,good,log):
    from verify_clip_export import preview,run
    feasible(ctypes.windll.shell32.IsUserAnAdmin(),"Storage checks need an elevated ephemeral runner")
    label="WM"+uuid.uuid4().hex[:9].upper()
    serial=uuid.uuid4().int & 0xffffffff or 1
    kernel=ctypes.windll.kernel32
    before=kernel.GetLogicalDrives()
    feasible(before,"No available drive inventory")
    image=work/"probe.vhd"
    identity=create_image(image,label,serial)
    log("vhd_created",kind="new fixed VHD file",bytes=identity[2],volume_size=93*MIB,label=label,sha256=digest(image))
    mounted=False
    drive=None
    def attach():
        nonlocal mounted,drive
        require(not mounted and file_identity(image)==identity,"Unsafe VHD remount")
        mounted=True # Ensure cleanup is attempted even if the OS mounted but enumeration times out.
        details=ps(PS_MOUNT,IMAGE=image,LABEL=label)
        letter=details["letter"].upper()
        require(re.fullmatch("[A-Z]",letter) and not before & (1 << (ord(letter)-65)),"Mount letter was already in use")
        drive=Path(letter+":\\")
        require(get_volume(drive)==(label,serial,"FAT32"),"Mounted volume identity did not match")
        log("vhd_attached",**details)
        return drive
    def detach():
        nonlocal mounted
        require(mounted and image.parent==work,"Unexpected VHD cleanup")
        report=ps(PS_DETACH,IMAGE=image)
        require(report["detached"],"VHD detach not confirmed")
        mounted=False
        require(file_identity(image)==identity,"Detached VHD identity changed")
        log("vhd_detached",confirmed=True)
    try:
        attach()
        folder_name="scratch-"+uuid.uuid4().hex
        folder=drive/folder_name
        folder.mkdir()
        marker=drive/"owner.txt"
        with marker.open("x",encoding="ascii") as f:
            f.write(folder_name)
            f.flush()
            os.fsync(f.fileno())
        lost=preview(api,mid,folder,"unmounted")
        require(lost["enough"] and not any(folder.iterdir()),"Disconnect precheck")
        detach()
        feasible(not drive.exists(),"Old drive letter still visible or reassigned")
        failure=run(api,lost,"failed")
        require(failure["failure_stage"]=="destination" and not folder.exists(),"Unmounted target not rejected")
        log("disconnected",stage=failure["failure_stage"],reason=failure["error"],mounted=False)
        attach()
        folder=drive/folder_name
        require((drive/"owner.txt").read_text(encoding="ascii")==folder_name and plain(folder) and not any(folder.iterdir()),"Remounted VHD marker and output residue")
        proof=preview(api,mid,folder,"limited")
        require(proof["enough"],"VHD initial space insufficient")
        usage=shutil.disk_usage(folder)
        require(get_volume(drive)==(label,serial,"FAT32") and 40*MIB<usage.free<=usage.total<=93*MIB,"Budget limited strictly to new VHD")
        budget=drive/"budget.bin"
        left=usage.free-9*MIB
        require(0<left<MAX_VHD,"VHD allocation bound")
        with budget.open("xb") as output:
            while left:
                n=min(left,MIB)
                require(output.write(os.urandom(n))==n,"Short write on private VHD")
                left-=n
            output.flush()
            os.fsync(output.fileno())
        thin=preview(api,mid,folder,"limit-check")
        require(not thin["enough"] and thin["free"]<thin["reserve"] and thin["free"]<=10*MIB,"Low-space preview")
        failure=run(api,proof,"failed")
        require(failure["failure_stage"]=="destination" and "空间" in failure["error"] and not any(folder.iterdir()),"Low-space job or residue")
        log("low_space",before=usage.free,free=thin["free"],reserve=thin["reserve"],reason=failure["error"],stage=failure["failure_stage"],empty=True)
        require(get_volume(drive)==(label,serial,"FAT32") and plain(budget) and budget.stat().st_size==usage.free-9*MIB,"Refuse to remove changed fixture")
        budget.unlink()
        good(folder,"vhd_recovered")
    finally:
        if mounted:
            detach()
        if not mounted and file_identity(image)==identity:
            image.unlink()
            log("private_image_removed",confirmed=True)


def run(args,log):
    feasible(sys.platform=="win32" and sys.version_info>=(3,11) and __debug__,"Need Windows Python >=3.11 without -O")
    feasible(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and
             os.environ.get("RUNNER_OS")=="Windows","Allowed only on a GitHub-hosted Windows runner")
    repo=args.repo.resolve(strict=True)
    proof=setup_repo(repo)
    log("candidate",**proof,checkout=str(repo))
    scratch=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    feasible(len(scratch.drive)==2 and scratch.drive[1]==":" and plain(scratch),"Need a local Windows runner temp path")
    work=scratch/("wm-"+uuid.uuid4().hex)
    work.mkdir()
    require(work.resolve()==work and plain(work),"Private scratch directory must not be redirected")
    log("fresh_private_paths",scratch=str(work),hosted=True,image=os.environ.get("ImageOS"),run_id=os.environ.get("GITHUB_RUN_ID"),
        run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),runner_arch=os.environ.get("RUNNER_ARCH"))
    prepare_paths(repo,work)
    try:
        detail=ps(PS_HOST,DRIVE=work.drive[0])
        log("runner_device_readonly",**detail)
    except Unsupported as e:
        detail={}
        log("runner_device_unavailable",detail=str(e))
    try:
        from verify_clip_export import make,import_and_save,TestClient
        from qcmix import db,utils
        from qcmix.api import app
        ffmpeg=utils.ffmpeg()
        ffprobe=utils.ffprobe()
    except (ImportError,FileNotFoundError,RuntimeError) as exc:
        raise Unsupported("Python project dependencies or FFmpeg missing: "+str(exc)) from exc
    require(Path(db.__file__).resolve().is_relative_to(repo/"backend") and
        utils.DATA_ROOT==work/"data" and db.LIBRARY_ROOT==work/"data/library","Wrong product code or fixture root")
    log("tools",ffmpeg=str(ffmpeg),ffprobe=str(ffprobe),python=sys.version.split()[0])
    db.init_db()
    with TestClient(app) as api:
        original=work/"source.mp4"
        make(ffmpeg,original,"320x240","25")
        sha=digest(original)
        mid=import_and_save(api,original,1.23,4.56)
        good=check_storage(api,mid,original,sha,log)
        dest=work/"host"
        dest.mkdir()
        good(dest,"runner_real_export")
        problems=[]
        try:
            recovered=verify_acl(api,work/"acl-fixture"/"acl-home",log)
            good(recovered,"runner_acl_recovered")
        except Unsupported as exc:
            problems.append(str(exc))
            log("acl_unavailable",reason=str(exc))
        try:
            virtual(api,mid,work,good,log)
        except Unsupported as exc:
            problems.append(str(exc))
            log("vhd_unavailable",reason=str(exc))
        require(digest(original)==sha and not list(work.rglob(".wamx-*.part")),"Original changed or temporary MP4 residue")
        log("source_preserved",sha256=sha)
        if not detail:
            problems.append("Unable to determine runner-visible disk type")
        feasible(not problems,"; ".join(problems))
    require(setup_repo(repo)==proof,"Source changed while testing")

def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--repo",type=Path,required=True)
    args.add_argument("--out",type=Path,required=True)
    args=args.parse_args()
    sys.stdout.reconfigure(encoding="utf-8",errors="replace")
    repo=args.repo.resolve()
    out=args.out.resolve()
    require(not out.is_relative_to(repo),"Refuse evidence writes inside the source checkout")
    if sys.platform=="win32":
        tmp=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
        require(out!=tmp and out.is_relative_to(tmp),"--out must be a new RUNNER_TEMP subdirectory")
    out.mkdir(parents=True,exist_ok=True)
    require(plain(out) and not any(out.iterdir()),"Use a private, empty evidence directory")
    script_hash=digest(Path(__file__))
    started=time.monotonic()
    events=[]
    error=""
    result=out/"disk.log"
    with result.open("x",encoding="utf-8") as stream:
        def log(event,**kw):
            row=dict(time_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),event=event,**kw)
            events.append(row)
            line=json.dumps(row,ensure_ascii=False)
            print(line,file=stream,flush=True)
            print(line,flush=True)
        log("started",candidate=HEAD,script_sha256=script_hash,scope=STORAGE_LIMIT)
        code=1
        try:
            run(args,log)
            code=0
        except Unsupported as exc:
            error=str(exc)
            code=2
            log("unsupported",reason=error)
        except BaseException as exc:
            error=f"{type(exc).__name__}: {exc}"
            log("exception",reason=error,traceback=traceback.format_exc())
        log("finished",exit_code=code,probes_complete=(code==0),scope=STORAGE_LIMIT)
    report=dict(id="windows:disk",expected_commit=HEAD,script_sha256=script_hash,exit_code=code,
        probes_complete=(code==0),physical_device_unplug_verified=False,coverage=STORAGE_LIMIT,
        elapsed=time.monotonic()-started,events=events,log=result.name,log_sha256=digest(result),
        run=os.environ.get("GITHUB_RUN_ID"),attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),error=error)
    with (out/"report.json").open("x",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
        f.write("\n")
    return code

if __name__=="__main__":
    sys.exit(main())
