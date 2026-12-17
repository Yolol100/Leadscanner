import test from "node:test";
import assert from "node:assert/strict";
import {canonicalReviewPayload,validateReviewPacket,clientMetadata} from "../cloudflare/commercial-review/src/review-contract.mjs";
const base={
 review_status:"REVIEW_REQUIRED",
 services:[{service:"SEO",fit_score:50,evidence_count:2,signal_codes:["indexability_blocker","metadata_missing"],
  evidence_refs:["ev-a","ev-b"],status:"POTENTIAL_FIT",evidence_assessment:"MINIMUM_CRITERIA_MET"}],
 evidence_items:[
  {evidence_ref:"ev-a",signal_code:"indexability_blocker",source_kind:"SEO_AUDIT",source_url:"https://example.nl/audit/1",observed_at:"2026-12-16T12:00:00+00:00",independence_key:"run-a"},
  {evidence_ref:"ev-b",signal_code:"metadata_missing",source_kind:"SEO_AUDIT",source_url:"https://example.nl/audit/2",observed_at:"2026-12-16T12:00:00+00:00",independence_key:"run-b"}],
 business:{name:"Voorbeeldbedrijf",website_url:"https://example.nl/"},
 required_evidence_refs:["ev-a","ev-b"],outreach_authorized:false,crm_writes:0,emails_sent:0,
};
async function makePacket(){
 const input={services:[{...base.services[0],signal_codes:[...base.services[0].signal_codes].sort(),evidence_refs:[...base.services[0].evidence_refs].sort()}],
  evidence_items:[...base.evidence_items].sort((a,b)=>a.evidence_ref.localeCompare(b.evidence_ref)),business:base.business};
 const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(canonicalReviewPayload(input)));
 const fingerprint=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 return {...base,score_fingerprint:fingerprint};
}
test("accepts an exact evidence-bound review packet",async()=>{
 const p=await makePacket();const result=await validateReviewPacket(p);
 assert.equal(result.business.name,"Voorbeeldbedrijf");assert.deepEqual(result.required_evidence_refs,["ev-a","ev-b"]);
});
test("rejects missing evidence, duplicate refs, or altered business identity",async()=>{
 const p=await makePacket();
 await assert.rejects(validateReviewPacket({...p,evidence_items:[p.evidence_items[0]]}));
 await assert.rejects(validateReviewPacket({...p,required_evidence_refs:["ev-a","ev-a"]}));
 await assert.rejects(validateReviewPacket({...p,business:{...p.business,name:"Ander bedrijf"}}));
});
test("rejects unsafe evidence URLs and contact data",async()=>{
 const p=await makePacket();
 await assert.rejects(validateReviewPacket({...p,evidence_items:[{...p.evidence_items[0],source_url:"https://127.0.0.1/private"},p.evidence_items[1]]}));
 await assert.rejects(validateReviewPacket({...p,business:{...p.business,email:"person@example.nl"}}));
});
test("client metadata is a public PKCE client with no refresh grant",()=>{
 const env={REVIEW_CLIENT_ID:"https://review.example.test/oauth/client.json",PUBLIC_ORIGIN:"https://review.example.test"};
 const metadata=clientMetadata(env);
 assert.deepEqual(metadata.grant_types,["authorization_code"]);assert.deepEqual(metadata.response_types,["code"]);
 assert.equal(metadata.token_endpoint_auth_method,"none");assert.equal(metadata.redirect_uris[0],"https://review.example.test/callback");
 assert.equal(metadata.scope,"sites:read leads:commercial-review");
});
