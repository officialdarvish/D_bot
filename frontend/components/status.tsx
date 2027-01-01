function statusClass(status?: string) {
  const s = String(status || '').toLowerCase();
  if (['expired','suspended','disconnected','revoked','disabled','cancelled','canceled','error','failed', 'rejected', 'deleted', 'inactive', 'blocked', 'unpaid'].some((x) => s.includes(x))) return 'red';
  if (['processing','review','pending','waiting','queued','provisioning'].some((x) => s.includes(x))) return 'yellow';
  if (['connected','done','enabled','paid', 'approved', 'completed', 'active', 'success'].some((x) => s.includes(x))) return 'green';
  return 'purple';
}

export function Status({text,tone,custom,live}:{text:string;tone?:string;custom?:string;live?:boolean}){
 return <span role={live?'status':undefined} className={'badge '+(tone||statusClass(text))} style={custom?{color:custom,background:custom+'18',borderColor:custom+'55'}:undefined}>{text}</span>
}
