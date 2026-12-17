import {canonicalReviewPayload,validateReviewPacket,clientMetadata} from "./review-contract.mjs";

const encoder = new TextEncoder();
const COOKIE = "__Host-webactueel-review";
const REVIEW_SCOPE = "leads:commercial-review";
const MAX_PACKET_BYTES = 65536;
const MAX_REQUEST_BYTES = 8192;
const SESSION_SECONDS = 8 * 60 * 60;
const STATE_SECONDS = 5 * 60;
const INGEST_SKEW_SECONDS = 300;
const ZERO_HASH = "0".repeat(64);

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      ...extra,
    },
  });
}
function redirect(location, setCookie) {
  const headers = new Headers({location,"cache-control":"no-store","referrer-policy":"no-referrer"});
  if (setCookie) headers.append("set-cookie", setCookie);
  return new Response(null,{status:303,headers});
}
function b64url(bytes) {
  let binary="";
  for (const byte of bytes) binary+=String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/g,"");
}
function fromB64url(value) {
  if (typeof value!=="string" || !/^[A-Za-z0-9_-]+$/.test(value)) throw new Error("invalid_base64url");
  const base64=value.replace(/-/g,"+").replace(/_/g,"/");
  const binary=atob(base64.padEnd(base64.length+(4-base64.length%4)%4,"="));
  return Uint8Array.from(binary,char=>char.charCodeAt(0));
}
function randomToken(size=32) {
  const bytes=new Uint8Array(size);crypto.getRandomValues(bytes);return b64url(bytes);
}
async function sha256(value) {
  const digest=await crypto.subtle.digest("SHA-256",encoder.encode(value));
  return [...new Uint8Array(digest)].map(byte=>byte.toString(16).padStart(2,"0")).join("");
}
function canonical(value) {
  if(value===null)return "null";
  if(typeof value==="boolean")return value?"true":"false";
  if(typeof value==="number"){if(!Number.isFinite(value))throw new Error("canonical_number_invalid");return JSON.stringify(value);}
  if(typeof value==="string")return JSON.stringify(value).replace(/[\u007f-\uffff]/g,char=>"\\u"+char.charCodeAt(0).toString(16).padStart(4,"0"));
  if(Array.isArray(value))return "["+value.map(canonical).join(",")+"]";
  if(typeof value==="object")return "{"+Object.keys(value).sort().map(key=>canonical(key)+":"+canonical(value[key])).join(",")+"}";
  throw new Error("canonical_type_invalid");
}
function exactStrings(value,expected) {
  if(!Array.isArray(value)||value.length!==expected.length)return false;
  const left=[...value].sort(),right=[...expected].sort();
  return left.every((item,index)=>item===right[index]);
}
async function readBoundedText(request,limit) {
  const declared=request.headers.get("content-length");
  if(declared!==null&&(!/^\d+$/.test(declared)||Number(declared)>limit))throw new Error("request_too_large");
  if(!request.body)return "";
  const reader=request.body.getReader(),chunks=[];let total=0;
  try{
    while(true){
      const {done,value}=await reader.read();if(done)break;
      total+=value.byteLength;if(total>limit){await reader.cancel();throw new Error("request_too_large");}
      chunks.push(value);
    }
  }finally{reader.releaseLock();}
  const bytes=new Uint8Array(total);let offset=0;
  for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.byteLength;}
  return new TextDecoder("utf-8",{fatal:true}).decode(bytes);
}
function getCookie(request,name) {
  const raw=request.headers.get("cookie")||"";
  for(const part of raw.split(";")){const [key,...value]=part.trim().split("=");if(key===name)return value.join("=");}
  return null;
}
function cookie(value,maxAge) {
  return COOKIE+"="+value+"; Path=/; Max-Age="+maxAge+"; Secure; HttpOnly; SameSite=Strict";
}
function requireSameOrigin(request,env) {
  if(request.headers.get("origin")!==env.PUBLIC_ORIGIN)throw new Error("origin_invalid");
  const site=request.headers.get("sec-fetch-site");
  if(site&&site!=="same-origin")throw new Error("fetch_site_invalid");
}
async function getSession(request,env) {
  const token=getCookie(request,COOKIE);
  if(!token||token.length<32||token.length>128)return null;
  const tokenHash=await sha256(token);
  const row=await env.REVIEW_DB.prepare(
    "SELECT reviewer_issuer, reviewer_subject, expires_at FROM review_sessions WHERE token_hash = ? AND expires_at > ?"
  ).bind(tokenHash,Math.floor(Date.now()/1000)).first();
  return row?{...row,token_hash:tokenHash}:null;
}
function metadata(env){return clientMetadata(env);}
async function beginLogin(env) {
  const state=randomToken(32),verifier=randomToken(32);
  const challenge=b64url(new Uint8Array(await crypto.subtle.digest("SHA-256",encoder.encode(verifier))));
  const expires=Math.floor(Date.now()/1000)+STATE_SECONDS;
  const now=Math.floor(Date.now()/1000);
  await env.REVIEW_DB.prepare("DELETE FROM oauth_states WHERE expires_at <= ?").bind(now).run();
  await env.REVIEW_DB.prepare("DELETE FROM review_sessions WHERE expires_at <= ?").bind(now).run();
  await env.REVIEW_DB.prepare("INSERT INTO oauth_states (state_hash, verifier, expires_at) VALUES (?, ?, ?)")
    .bind(await sha256(state),verifier,expires).run();
  const authorize=new URL("/oauth/authorize",env.REVIEW_ISSUER);
  authorize.searchParams.set("client_id",env.REVIEW_CLIENT_ID);
  authorize.searchParams.set("redirect_uri",env.PUBLIC_ORIGIN+"/callback");
  authorize.searchParams.set("response_type","code");
  authorize.searchParams.set("scope","sites:read "+REVIEW_SCOPE);
  authorize.searchParams.set("resource",env.REVIEW_RESOURCE);
  authorize.searchParams.set("state",state);
  authorize.searchParams.set("code_challenge",challenge);
  authorize.searchParams.set("code_challenge_method","S256");
  return redirect(authorize.toString());
}
async function callback(request,env) {
  const url=new URL(request.url),code=url.searchParams.get("code"),state=url.searchParams.get("state");
  if(!code||code.length>512||!state||state.length>128)return redirect("/review?login=failed");
  const verifier=await env.REVIEW_DB.prepare(
    "DELETE FROM oauth_states WHERE state_hash = ? AND expires_at > ? RETURNING verifier"
  ).bind(await sha256(state),Math.floor(Date.now()/1000)).first("verifier");
  if(!verifier)return redirect("/review?login=failed");
  const tokenResponse=await env.AUTH_SERVER.fetch(new Request(env.REVIEW_ISSUER+"/oauth/token",{
    method:"POST",headers:{"content-type":"application/x-www-form-urlencoded","cache-control":"no-store"},
    body:new URLSearchParams({grant_type:"authorization_code",client_id:env.REVIEW_CLIENT_ID,code,
      redirect_uri:env.PUBLIC_ORIGIN+"/callback",code_verifier:verifier,resource:env.REVIEW_RESOURCE}),
  }));
  if(!tokenResponse.ok||tokenResponse.redirected)return redirect("/review?login=failed");
  const tokenData=JSON.parse(await readBoundedText(tokenResponse,16384));
  if(typeof tokenData.access_token!=="string"||tokenData.access_token.length<32||
     tokenData.access_token.length>8192||typeof tokenData.token_type!=="string"||
     tokenData.token_type.toLowerCase()!=="bearer")return redirect("/review?login=failed");
  const claims=await env.AUTH_SERVER.validateToken(env.REVIEW_RESOURCE,tokenData.access_token);
  const scope=Array.isArray(claims?.scope)?claims.scope:[];
  if(!claims||claims.audience!==env.REVIEW_RESOURCE||claims.clientId!==env.REVIEW_CLIENT_ID||
     claims.userId!==env.REVIEW_OWNER_GITHUB_ID||claims.props?.tenantId!==env.REVIEW_TENANT_ID||
     !exactStrings(scope,["sites:read",REVIEW_SCOPE]))return redirect("/review?login=failed");
  const sessionToken=randomToken(32),sessionHash=await sha256(sessionToken);
  const expires=Math.floor(Date.now()/1000)+SESSION_SECONDS;
  await env.REVIEW_DB.prepare(
    "INSERT INTO review_sessions (token_hash, reviewer_issuer, reviewer_subject, expires_at, created_at) VALUES (?, ?, ?, ?, ?)"
  ).bind(sessionHash,env.REVIEW_ISSUER,claims.userId,expires,Math.floor(Date.now()/1000)).run();
  return redirect("/review",cookie(sessionToken,SESSION_SECONDS));
}
let githubJwksCache = null;
let githubJwksExpiresAt = 0;
function decodeJwtPart(value) {
  return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(fromB64url(value)));
}
async function getGitHubJwks(fetcher = fetch) {
  if(githubJwksCache&&githubJwksExpiresAt>Date.now())return githubJwksCache;
  const response=await fetcher("https://token.actions.githubusercontent.com/.well-known/jwks",{
    headers:{accept:"application/json"},redirect:"manual",signal:AbortSignal.timeout(5000),
  });
  if(!response.ok||response.redirected)throw new Error("github_oidc_jwks_unavailable");
  const data=JSON.parse(await readBoundedText(response,65536));
  if(!Array.isArray(data.keys)||data.keys.length===0)throw new Error("github_oidc_jwks_invalid");
  githubJwksCache=data.keys;githubJwksExpiresAt=Date.now()+300000;
  return githubJwksCache;
}
export async function verifyGitHubActionsToken(token,env,fetcher=fetch) {
  if(typeof token!=="string"||token.length<100||token.length>8192)throw new Error("github_oidc_token_invalid");
  const parts=token.split(".");
  if(parts.length!==3)throw new Error("github_oidc_token_invalid");
  const header=decodeJwtPart(parts[0]),claims=decodeJwtPart(parts[1]);
  if(header.alg!=="RS256"||typeof header.kid!=="string"||!header.kid||
     claims.iss!=="https://token.actions.githubusercontent.com")throw new Error("github_oidc_token_invalid");
  const keys=await getGitHubJwks(fetcher);
  const jwk=keys.find(key=>key.kid===header.kid&&key.kty==="RSA"&&
    (!key.use||key.use==="sig")&&(!key.alg||key.alg==="RS256")&&
    (!Array.isArray(key.key_ops)||key.key_ops.includes("verify")));
  if(!jwk)throw new Error("github_oidc_signing_key_unknown");
  const key=await crypto.subtle.importKey("jwk",jwk,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
  const signature=fromB64url(parts[2]),signingInput=encoder.encode(parts[0]+"."+parts[1]);
  if(!await crypto.subtle.verify("RSASSA-PKCS1-v1_5",key,signature,signingInput))
    throw new Error("github_oidc_signature_invalid");
  const now=Math.floor(Date.now()/1000),audiences=Array.isArray(claims.aud)?claims.aud:[claims.aud];
  const invalid=[];
  if(!audiences.includes(env.GITHUB_OIDC_AUDIENCE))invalid.push("audience");
  if(!Number.isInteger(claims.exp)||claims.exp<=now)invalid.push("expiry");
  if(!Number.isInteger(claims.iat)||claims.iat>now+60||now-claims.iat>600||claims.exp-claims.iat>600)invalid.push("issued_at");
  if(claims.nbf!==undefined&&(!Number.isInteger(claims.nbf)||claims.nbf>now+60))invalid.push("not_before");
  if(claims.repository!=="Yolol100/Leadscanner")invalid.push("repository");
  if(claims.repository_owner!=="Yolol100")invalid.push("repository_owner");
  if(claims.actor_id!==env.GITHUB_OIDC_ACTOR_ID)invalid.push("actor_id");
  if(claims.ref!==env.GITHUB_OIDC_REF)invalid.push("ref");
  if(claims.sub!=="repo:Yolol100/Leadscanner:ref:"+env.GITHUB_OIDC_REF)invalid.push("subject");
  if(claims.workflow_ref!==env.GITHUB_OIDC_WORKFLOW_REF)invalid.push("workflow_ref");
  if(claims.event_name!=="workflow_dispatch")invalid.push("event_name");
  if(typeof claims.run_id!=="string"||!/^\\d{6,20}$/.test(claims.run_id))invalid.push("run_id");
  if(typeof claims.run_attempt!=="string"||!/^\\d{1,3}$/.test(claims.run_attempt)||Number(claims.run_attempt)<1)invalid.push("run_attempt");
  if(invalid.length)throw new Error("github_oidc_claims_invalid:"+invalid.join(","));
  return claims;
}
async function ingestPacket(request,env) {
  if(!(request.headers.get("content-type")||"").toLowerCase().startsWith("application/json"))
    return json({error:"content_type_invalid"},415);
  const match=(request.headers.get("authorization")||"").match(/^Bearer ([A-Za-z0-9._-]+)$/);
  if(!match)return json({error:"github_oidc_required"},401);
  let claims;
  try{claims=await verifyGitHubActionsToken(match[1],env);}
  catch{return json({error:"github_oidc_invalid"},401);}
  const raw=await readBoundedText(request,MAX_PACKET_BYTES),payload=JSON.parse(raw);
  const expected="gha-"+claims.run_id+"-"+claims.run_attempt;
  if(!payload||typeof payload!=="object"||payload.request_id!==expected)
    return json({error:"ingest_payload_invalid"},400);
  const packet=await validateReviewPacket(payload.packet),now=Math.floor(Date.now()/1000);
  try{
    await env.REVIEW_DB.batch([
      env.REVIEW_DB.prepare("INSERT INTO ingest_requests (request_id, packet_fingerprint, created_at) VALUES (?, ?, ?)")
        .bind(payload.request_id,packet.score_fingerprint,now),
      env.REVIEW_DB.prepare("INSERT INTO review_packets (packet_fingerprint, packet_json, created_at) VALUES (?, ?, ?)")
        .bind(packet.score_fingerprint,canonical(packet),now),
    ]);
  }catch{return json({error:"packet_already_received_or_conflict"},409);}
  return json({accepted:true,review_status:"REVIEW_REQUIRED",request_id:payload.request_id},202);
}
async function listPackets(env) {
  const result=await env.REVIEW_DB.prepare(
    "SELECT p.packet_fingerprint, p.packet_json, p.created_at FROM review_packets p LEFT JOIN review_events e ON e.packet_fingerprint=p.packet_fingerprint WHERE e.event_id IS NULL ORDER BY p.created_at DESC LIMIT 100"
  ).all();
  return (result.results||[]).map(row=>({packet_fingerprint:row.packet_fingerprint,created_at:row.created_at,packet:JSON.parse(row.packet_json)}));
}
async function decide(request,env,session,fingerprint) {
  requireSameOrigin(request,env);
  const body=JSON.parse(await readBoundedText(request,MAX_REQUEST_BYTES));
  if(!body||!["APPROVE_POTENTIAL_FIT","REJECT_POTENTIAL_FIT"].includes(body.decision)||
     typeof body.score_fingerprint!=="string"||!Array.isArray(body.reviewed_evidence_refs))
    return json({error:"review_decision_invalid"},400);
  const row=await env.REVIEW_DB.prepare("SELECT packet_json FROM review_packets WHERE packet_fingerprint=?")
    .bind(fingerprint).first();
  if(!row)return json({error:"review_packet_not_found"},404);
  const packet=JSON.parse(row.packet_json);
  if(body.score_fingerprint!==packet.score_fingerprint||
     !exactStrings(body.reviewed_evidence_refs,packet.required_evidence_refs)||
     body.reviewed_evidence_refs.length!==new Set(body.reviewed_evidence_refs).size)
    return json({error:"review_evidence_incomplete_or_changed"},409);
  const reviewedAt=new Date().toISOString();
  const head=await env.REVIEW_DB.prepare("SELECT head_hash FROM ledger_head WHERE id=1").first();
  if(!head)return json({error:"review_ledger_unavailable"},503);
  const event={
    packet_fingerprint:fingerprint,decision:body.decision,
    reviewer_issuer:session.reviewer_issuer,reviewer_subject:session.reviewer_subject,
    reviewer_session_hash:session.token_hash,reviewed_at:reviewedAt,
    evidence_refs:[...body.reviewed_evidence_refs].sort(),previous_hash:head.head_hash,
  };
  const eventJson=canonical(event),eventHash=await sha256(eventJson),eventNonce=randomToken(24);
  try{
    await env.REVIEW_DB.prepare(
      "INSERT INTO review_events (packet_fingerprint,event_nonce,decision,reviewer_issuer,reviewer_subject,reviewer_session_hash,reviewed_at,evidence_refs_json,previous_hash,event_json,event_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
    ).bind(fingerprint,eventNonce,body.decision,session.reviewer_issuer,session.reviewer_subject,
      session.token_hash,reviewedAt,canonical(event.evidence_refs),event.previous_hash,eventJson,eventHash).run();
  }catch{return json({error:"review_already_recorded_or_ledger_conflict"},409);}
  return json({review_status:body.decision==="APPROVE_POTENTIAL_FIT"?
    "HUMAN_APPROVED_POTENTIAL_FIT":"HUMAN_REJECTED_POTENTIAL_FIT",
    audit_event_hash:eventHash,outreach_authorized:false,crm_writes:0,emails_sent:0});
}
async function verifyLedger(env) {
  const rows=await env.REVIEW_DB.prepare("SELECT event_json,previous_hash,event_hash FROM review_events ORDER BY event_id").all();
  let previous="0".repeat(64);
  for(const row of rows.results||[]){
    if(row.previous_hash!==previous)return {valid:false,reason:"previous_hash_mismatch"};
    const parsed=JSON.parse(row.event_json);
    if(parsed.previous_hash!==previous||await sha256(canonical(parsed))!==row.event_hash)
      return {valid:false,reason:"event_hash_mismatch"};
    previous=row.event_hash;
  }
  const head=await env.REVIEW_DB.prepare("SELECT head_hash FROM ledger_head WHERE id=1").first();
  return {valid:!!head&&head.head_hash===previous,events:(rows.results||[]).length,head_hash:previous};
}
const REVIEW_CSS = [
"body{font:16px system-ui,sans-serif;max-width:980px;margin:40px auto;padding:0 20px;color:#17202a}",
"header{display:flex;justify-content:space-between;align-items:center;gap:16px}article{border:1px solid #ccd2d8;border-radius:10px;padding:20px;margin:20px 0}",
"small,.muted{color:#59636e}.evidence{padding:12px 0;border-top:1px solid #e1e5e8}button{padding:10px 14px;margin:8px 8px 0 0;cursor:pointer}",
".notice{background:#f2f5f7;padding:12px;border-radius:8px}"
].join("\n");

const REVIEW_JS = [
"const statusNode=document.getElementById('status'),itemsNode=document.getElementById('items');",
"function node(tag,text){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;}",
"async function load(){const response=await fetch('/api/review-packets',{cache:'no-store'});if(response.status===401){location.href='/login';return;}if(!response.ok){statusNode.textContent='Beoordelingen konden niet worden geladen.';return;}const data=await response.json();itemsNode.replaceChildren();statusNode.textContent=data.items.length+' openstaande beoordelingen';",
"for(const entry of data.items){const p=entry.packet,card=node('article');card.append(node('h2',p.business.name));const site=node('a',p.business.website_url);site.href=p.business.website_url;site.target='_blank';site.rel='noopener noreferrer';card.append(site);",
"card.append(node('p','Diensten: '+p.services.map(s=>s.service+' ('+s.fit_score+'/100)').join(', ')));card.append(node('p','Bewijs: '+p.required_evidence_refs.length+' onafhankelijke referenties'));const checked=[];",
"for(const ev of p.evidence_items){const row=node('div');row.className='evidence';const label=node('label'),box=node('input');box.type='checkbox';box.addEventListener('change',()=>{if(box.checked)checked.push(ev.evidence_ref);else{const i=checked.indexOf(ev.evidence_ref);if(i>=0)checked.splice(i,1);}});label.append(box,document.createTextNode(' Gecontroleerd: '+ev.signal_code+' — '+ev.source_kind+' — '+ev.observed_at+' '));const link=node('a','Open bewijs');link.href=ev.source_url;link.target='_blank';link.rel='noopener noreferrer';row.append(label,link);card.append(row);}",
"const actions=node('div');for(const decision of ['APPROVE_POTENTIAL_FIT','REJECT_POTENTIAL_FIT']){const button=node('button',decision==='APPROVE_POTENTIAL_FIT'?'Potentiële aansluiting goedkeuren':'Afwijzen');button.disabled=true;card.addEventListener('change',()=>button.disabled=checked.length!==p.required_evidence_refs.length);",
"button.addEventListener('click',async()=>{button.disabled=true;const r=await fetch('/api/review-packets/'+encodeURIComponent(entry.packet_fingerprint)+'/decision',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({decision,score_fingerprint:p.score_fingerprint,reviewed_evidence_refs:checked})});if(r.ok){await load();}else{statusNode.textContent='Beoordeling niet opgeslagen; controleer de gegevens opnieuw.';button.disabled=false;}});actions.append(button);}card.append(actions);itemsNode.append(card);}}",
"document.getElementById('logout').addEventListener('click',async()=>{await fetch('/logout',{method:'POST'});location.href='/login';});load();"
].join("\n");

const REVIEW_HTML=[
"<!doctype html><html lang=\"nl\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
"<title>Webactueel — commerciële beoordeling</title><link rel=\"stylesheet\" href=\"/review.css\"></head><body>",
"<header><h1>Commerciële beoordelingen</h1><button id=\"logout\">Uitloggen</button></header>",
"<p class=\"notice\">Alle beoordelingen zijn intern. Goedkeuring geeft geen toestemming voor CRM-wijzigingen of commerciële benadering.</p>",
"<div id=\"status\" class=\"muted\">Beoordelingen laden…</div><main id=\"items\"></main>",
"<script src=\"/review.js\" defer></script></body></html>"
].join("");
export default {
  async fetch(request,env) {
    try{
      const url=new URL(request.url);
      if(url.origin!==env.PUBLIC_ORIGIN)return json({error:"origin_invalid"},400);
      if(request.method==="GET"&&url.pathname==="/health")return json({ok:true,mode:"staging",production_integration:false});
      if(request.method==="GET"&&url.pathname==="/oauth/client.json")return json(clientMetadata(env));
      if(request.method==="GET"&&url.pathname==="/login")return await beginLogin(env);
      if(request.method==="GET"&&url.pathname==="/callback")return await callback(request,env);
      if(request.method==="POST"&&url.pathname==="/logout"){
        requireSameOrigin(request,env);const token=getCookie(request,COOKIE);
        if(token)await env.REVIEW_DB.prepare("DELETE FROM review_sessions WHERE token_hash=?").bind(await sha256(token)).run();
        return redirect("/login",cookie("",0));
      }
      if(request.method==="GET"&&url.pathname==="/review.css")return new Response(REVIEW_CSS,{headers:{"content-type":"text/css; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"}});
      if(request.method==="GET"&&url.pathname==="/review.js")return new Response(REVIEW_JS,{headers:{"content-type":"application/javascript; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"}});
      if(request.method==="GET"&&url.pathname==="/review"){
        const session=await getSession(request,env);if(!session)return redirect("/login");
        return new Response(REVIEW_HTML,{headers:{
          "content-type":"text/html; charset=utf-8","cache-control":"no-store",
          "content-security-policy":"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
          "referrer-policy":"no-referrer","x-content-type-options":"nosniff",
        }});
      }
      if(request.method==="POST"&&url.pathname==="/api/review-packets")return await ingestPacket(request,env);
      if(request.method==="GET"&&url.pathname==="/api/review-packets"){
        const session=await getSession(request,env);if(!session)return json({error:"unauthorized"},401);
        return json({items:await listPackets(env)});
      }
      if(request.method==="GET"&&url.pathname==="/api/audit/verify"){
        const session=await getSession(request,env);if(!session)return json({error:"unauthorized"},401);
        return json(await verifyLedger(env));
      }
      const match=url.pathname.match(/^\/api\/review-packets\/([a-f0-9]{64})\/decision$/);
      if(request.method==="POST"&&match){
        const session=await getSession(request,env);if(!session)return json({error:"unauthorized"},401);
        return await decide(request,env,session,match[1]);
      }
      return json({error:"not_found"},404);
    }catch(error){
      console.error(JSON.stringify({message:"commercial review request failed",
        error:error instanceof Error?error.message:"unknown",path:new URL(request.url).pathname}));
      return json({error:"request_failed"},400);
    }
  },
};
