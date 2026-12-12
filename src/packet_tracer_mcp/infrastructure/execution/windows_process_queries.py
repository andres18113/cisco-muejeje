"""Read-only process queries for the local Windows PowerShell host."""

# The classic WMI cmdlet uses a different local client from Get-CimInstance.
# It remained observable during the Windows CIM account-lookup failure in E13.
WMI_PROCESS_QUERY = "Get-WmiObject -Class Win32_Process -ErrorAction Stop"
PACKET_TRACER_WMI_QUERY = WMI_PROCESS_QUERY + " -Filter \"Name LIKE 'PacketTracer%'\""

# Keep the provider's microsecond precision. A Get-Process creation time can
# retain a further digit from the kernel.
WMI_CREATION_TIME_UTC = (
    "[System.Management.ManagementDateTimeConverter]"
    "::ToDateTime($item.CreationDate).ToUniversalTime()"
)
