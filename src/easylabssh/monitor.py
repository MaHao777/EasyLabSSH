from .ssh import ps_literal


SYSTEM_METRICS = r"""
try{
Add-Type -Namespace Lab -Name Native -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)]
public struct Mem { public uint len, load; public ulong total, free, p, q, v, w, x; }
[DllImport("kernel32.dll")] public static extern bool GlobalMemoryStatusEx(ref Mem m);
[DllImport("kernel32.dll")] public static extern bool GetSystemTimes(out long i,out long k,out long u);
public static Mem Memory() {
    Mem m=new Mem(); m.len=(uint)Marshal.SizeOf(typeof(Mem));
    if(!GlobalMemoryStatusEx(ref m)) throw new Exception("Memory sample failed"); return m;
}
public static double Load() {
    long i,k,u,j,l,v;
    if(!GetSystemTimes(out i,out k,out u)) return -1;
    System.Threading.Thread.Sleep(200);
    if(!GetSystemTimes(out j,out l,out v) || l+v<=k+u) return -1;
    return 100.0*(1.0-(double)(j-i)/(l+v-k-u));
}
'@
$m=[Lab.Native]::Memory();$mem=@{total=$m.total;free=$m.free};
$name=(Get-ItemProperty 'HKLM:\HARDWARE\DESCRIPTION\System\CentralProcessor\0').ProcessorNameString;
$cpu=@{name=$name.Trim();load=[Lab.Native]::Load();cores=[Environment]::ProcessorCount};
}catch{};
try {$disks=@([IO.DriveInfo]::GetDrives()|Where-Object {$_.IsReady -and $_.DriveType -eq 'Fixed'}|
ForEach-Object {@{id=$_.Name;label=$_.VolumeLabel;total=$_.TotalSize;free=$_.TotalFreeSpace}})}catch{};
"""


class MonitorService:
    def __init__(self, session):
        self.session = session

    def read(self):
        port = self.session.profile.port
        target_port = ps_literal(f":{port}$")
        return self.session.json(
            "$cpu=$mem=$links=$null;$disks=@();$gpu=@();" + SYSTEM_METRICS +
            "try{$n=Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue | Select-Object -First 1;"
            "if($n){$gpu=@(& $n.Source --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu "
            "--format=csv,noheader,nounits 2>$null | Where-Object {$_ -match ','})}}catch{};"
            "try{$seen=@{};$count=0;$rows= & netstat.exe -na;"
            f"if($LASTEXITCODE -eq 0){{$rows | ForEach-Object {{$f=$_.Trim() -split '\\s+';"
            f"if($f.Count -ge 4 -and $f[0] -eq 'TCP' -and $f[1] -match {target_port} "
            "-and $f[3] -eq 'ESTABLISHED') {"
            "$ip=($f[2] -replace ':\\d+$','').Trim('[',']');"
            "$addr=[Net.IPAddress]::Parse($ip);"
            "if($addr.IsIPv4MappedToIPv6){$addr=$addr.MapToIPv4()};"
            "$seen[$addr.ToString()]=$true;$count++"
            "}};"
            "$links=@{devices=$seen.Count;sessions=$count}}}catch{};"
            "@{host=$env:COMPUTERNAME;cpu=$cpu;memory=$mem;disks=$disks;gpu=$gpu;ssh=$links} | "
            "ConvertTo-Json -Compress -Depth 5"
        )
