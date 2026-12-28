"""Expose the native scan script and the original lease reader imports."""

from ...domain.enterprise.services.dhcp_lease_evidence import normalized_mac
from ...domain.enterprise.services.dhcp_lease_scan import (
    INDEX_END_SEMANTICS,
    READER_CONTRACT,
    LeaseReaderContext,
    decode_scan,
    reader_context,
)

__all__ = [
    "INDEX_END_SEMANTICS",
    "LEASE_SCAN_SCRIPT",
    "READER_CONTRACT",
    "LeaseReaderContext",
    "decode_scan",
    "normalized_mac",
    "reader_context",
]

# Raw index and field observations are separate. Every bounded index is read,
# including indices following an apparent end. Inputs are serialized by callers.
LEASE_SCAN_SCRIPT = (
    "function __leaseScan(p,w){var entries=[];for(var j=0;j<w;j++){"
    "var e={index:j,return_kind:'',error:'',row:null},r=null,read=false;"
    "try{r=p.getLeaseAt(j);read=true;}catch(x){e.return_kind='throw';"
    "e.error=__leaseError(x);}if(read){if(r===null){e.return_kind='null';}"
    "else if(r===undefined){e.return_kind='undefined';}else{"
    "e.return_kind=typeof r;if(typeof r==='object'){try{var row={};"
    "var fields=['ipAddress','macAddress','leaseTime','port'];"
    "for(var k=0;k<fields.length;k++){var f=fields[k],v=r[f];"
    "row[f+'_type']=typeof v;row[f]=f==='leaseTime'?v:String(v);}e.row=row;"
    "}catch(x){e.return_kind='field_throw';e.error=__leaseError(x);}}}}"
    "entries.push(e);}return entries;}"
)
