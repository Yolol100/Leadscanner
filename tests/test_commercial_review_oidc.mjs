import test from "node:test";
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import {verifyGitHubActionsToken} from "../cloudflare/commercial-review/src/index.mjs";

const encoder=new TextEncoder();
const b64=value=>Buffer.from(value).toString("base64url");
const now=Math.floor(Date.now()/1000);
const env={
  GITHUB_OIDC_AUDIENCE:"webactueel-commercial-review-staging",
  GITHUB_OIDC_ACTOR_ID:"22932777",
  GITHUB_OIDC_REF:"refs/heads/feature/commercial-fit-evidence-offline",
  GITHUB_OIDC_WORKFLOW_REF:"Yolol100/Leadscanner/.github/workflows/commercial-review-staging.yml@refs/heads/feature/commercial-fit-evidence-offline",
};
const keyPair=await webcrypto.subtle.generateKey({
  name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"
},true,["sign","verify"]);
const jwk=await webcrypto.subtle.exportKey("jwk",keyPair.publicKey);
jwk.kid="unit-test-github-key";jwk.alg="RS256";jwk.use="sig";
let jwksCalls=0;
const fetcher=async url=>{
  assert.equal(url,"https://token.actions.githubusercontent.com/.well-known/jwks");
  jwksCalls++;
  return new Response(JSON.stringify({keys:[jwk]}),{status:200,headers:{"content-type":"application/json"}});
};
function claims(overrides={}) {
  return {
    iss:"https://token.actions.githubusercontent.com",aud:env.GITHUB_OIDC_AUDIENCE,
    iat:now-10,nbf:now-10,exp:now+240,
    repository:"Yolol100/Leadscanner",repository_owner:"Yolol100",actor_id:"22932777",
    ref:env.GITHUB_OIDC_REF,sub:"repo:Yolol100/Leadscanner:ref:"+env.GITHUB_OIDC_REF,
    workflow_ref:env.GITHUB_OIDC_WORKFLOW_REF,event_name:"workflow_dispatch",
    run_id:"1234567890",run_attempt:"1",...overrides,
  };
}
async function token(payload) {
  const header=b64(JSON.stringify({alg:"RS256",typ:"JWT",kid:jwk.kid}));
  const body=b64(JSON.stringify(payload)),input=header+"."+body;
  const signature=await webcrypto.subtle.sign("RSASSA-PKCS1-v1_5",keyPair.privateKey,encoder.encode(input));
  return input+"."+Buffer.from(signature).toString("base64url");
}

test("accepts only a valid signed token from the pinned manual Leadscanner workflow",async()=>{
  const value=await verifyGitHubActionsToken(await token(claims()),env,fetcher);
  assert.equal(value.repository,"Yolol100/Leadscanner");
  assert.equal(value.run_id,"1234567890");
  assert.equal(jwksCalls,1);
});
test("rejects valid signatures with an unapproved repo, actor, branch, workflow or event",async()=>{
  for(const patch of [
    {repository:"attacker/Leadscanner"},{actor_id:"987654321"},{ref:"refs/heads/main"},
    {workflow_ref:"Yolol100/Leadscanner/.github/workflows/other.yml@refs/heads/main"},
    {event_name:"pull_request"},{aud:"another-audience"},{exp:now-1},{iat:now+120},{run_attempt:"0"},
  ]) await assert.rejects(verifyGitHubActionsToken(await token(claims(patch)),env,fetcher));
});
test("rejects tampered token signatures",async()=>{
  const parts=(await token(claims())).split(".");
  parts[2]=(parts[2][0]==="A"?"B":"A")+parts[2].slice(1);
  await assert.rejects(verifyGitHubActionsToken(parts.join("."),env,fetcher));
});
