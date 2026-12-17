const encoder = new TextEncoder();
export const REVIEW_SCOPE = "leads:commercial-review";

export function hasRequiredReviewScopes(scope) {
  return Array.isArray(scope) && scope.length === 2 &&
    scope.includes("sites:read") && scope.includes(REVIEW_SCOPE);
}
const ALLOWED_SERVICES = new Set(["WEB_DESIGN","SEO","SEA","CRO","ANALYTICS","CONTENT_MARKETING","SOCIAL_ADVERTISING","LINKBUILDING"]);
const ALLOWED_SOURCES = new Set(["SEO_AUDIT","UX_AUDIT"]);
const ALLOWED_SIGNALS = new Set([
  "mobile_navigation_problem","mobile_layout_overflow","broken_images_observed","broken_contact_path","core_web_vitals_poor",
  "indexability_blocker","metadata_missing","structured_data_missing","organic_visibility_gap","content_gap",
  "paid_search_observed","landing_page_conversion_issue","conversion_tracking_missing","contact_cta_not_observed",
  "booking_link_not_observed","analytics_tracking_missing","call_tracking_missing","social_campaign_observed",
  "campaign_landing_mismatch","social_conversion_tracking_missing","documented_authority_gap"
]);

export function canonicalReviewPayload(value) {
  function encode(item) {
    if (item === null) return "null";
    if (typeof item === "boolean") return item ? "true" : "false";
    if (typeof item === "number") {
      if (!Number.isFinite(item)) throw new Error("review_number_invalid");
      return JSON.stringify(item);
    }
    if (typeof item === "string") {
      return JSON.stringify(item).replace(/[\u007f-\uffff]/g,
        char => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"));
    }
    if (Array.isArray(item)) return "[" + item.map(encode).join(",") + "]";
    if (typeof item === "object") {
      return "{" + Object.keys(item).sort().map(key => encode(key) + ":" + encode(item[key])).join(",") + "}";
    }
    throw new Error("review_type_invalid");
  }
  return encode(value);
}

function normalizeServices(services) {
  if (!Array.isArray(services) || services.length === 0) throw new Error("review_services_missing");
  return services.map(item => {
    if (!item || typeof item !== "object" || Array.isArray(item) ||
        typeof item.service !== "string" || !ALLOWED_SERVICES.has(item.service) ||
        !Number.isInteger(item.fit_score) || item.fit_score < 30 || item.fit_score > 100 ||
        !Number.isInteger(item.evidence_count) || item.evidence_count < 2 ||
        item.status !== "POTENTIAL_FIT" || item.evidence_assessment !== "MINIMUM_CRITERIA_MET" ||
        !Array.isArray(item.signal_codes) || item.signal_codes.length === 0 ||
        item.signal_codes.some(code => typeof code !== "string" || !ALLOWED_SIGNALS.has(code)) ||
        !Array.isArray(item.evidence_refs) || item.evidence_refs.length === 0 ||
        item.evidence_refs.some(ref => typeof ref !== "string" || !ref) ||
        new Set(item.evidence_refs).size !== item.evidence_refs.length) {
      throw new Error("review_service_invalid");
    }
    return {
      service: item.service, fit_score: item.fit_score, evidence_count: item.evidence_count,
      signal_codes: [...item.signal_codes].sort(), evidence_refs: [...item.evidence_refs].sort(),
      status: item.status, evidence_assessment: item.evidence_assessment,
    };
  }).sort((a,b)=>a.service.localeCompare(b.service));
}
function normalizeEvidence(items) {
  const keys=["evidence_ref","signal_code","source_kind","source_url","observed_at","independence_key"];
  if(!Array.isArray(items)||items.length===0)throw new Error("review_evidence_missing");
  return items.map(item=>{
    if(!item||typeof item!=="object"||Array.isArray(item)||keys.some(key=>typeof item[key]!=="string"||!item[key])||
       Object.keys(item).some(key=>!keys.includes(key)))throw new Error("review_evidence_invalid");
    if (!ALLOWED_SOURCES.has(item.source_kind) || !ALLOWED_SIGNALS.has(item.signal_code))
      throw new Error("review_evidence_kind_invalid");
    const url=new URL(item.source_url);
    const host=url.hostname.toLowerCase();
    const ipLiteral=/^[0-9.]+$/.test(host)||host.includes(":");
    const observed=Date.parse(item.observed_at);
    if(url.protocol!=="https:"||url.username||url.password||url.search||url.hash||(url.port&&url.port!=="443")||
       !host.includes(".")||host.endsWith(".")||ipLiteral||/(^|\\.)(localhost|local|internal|test|invalid)$/i.test(host)||
       !Number.isFinite(observed)||observed>Date.now()||Date.now()-observed>90*24*60*60*1000)
      throw new Error("review_evidence_url_or_age_invalid");
    return Object.fromEntries(keys.map(key=>[key,item[key]]));
  }).sort((a,b)=>a.evidence_ref.localeCompare(b.evidence_ref));
}
function normalizeBusiness(business) {
  if(!business||typeof business!=="object"||Array.isArray(business)||
     Object.keys(business).some(key=>!["name","website_url"].includes(key))||
     typeof business.name!=="string"||!business.name.trim()||typeof business.website_url!=="string")
    throw new Error("review_business_invalid");
  const url=new URL(business.website_url);
  const host=url.hostname.toLowerCase();
  const ipLiteral=/^[0-9.]+$/.test(host)||host.includes(":");
  if(url.protocol!=="https:"||url.username||url.password||url.search||url.hash||(url.port&&url.port!=="443")||
     !host.includes(".")||host.endsWith(".")||ipLiteral||/(^|\\.)(localhost|local|internal|test|invalid)$/i.test(host))
    throw new Error("review_business_url_invalid");
  return {name:business.name.trim(),website_url:business.website_url};
}
export async function validateReviewPacket(packet) {
  if(!packet||typeof packet!=="object"||Array.isArray(packet)||packet.review_status!=="REVIEW_REQUIRED"||
     packet.outreach_authorized!==false||packet.crm_writes!==0||packet.emails_sent!==0)
    throw new Error("review_packet_invalid");
  const services=normalizeServices(packet.services),evidenceItems=normalizeEvidence(packet.evidence_items),business=normalizeBusiness(packet.business);
  const refs=[...new Set(services.flatMap(item=>item.evidence_refs))].sort(),evidenceRefs=evidenceItems.map(item=>item.evidence_ref);
  if(refs.length!==evidenceRefs.length||refs.some((ref,index)=>ref!==evidenceRefs[index])||
     !Array.isArray(packet.required_evidence_refs)||refs.length!==packet.required_evidence_refs.length||
     refs.some((ref,index)=>ref!==[...packet.required_evidence_refs].sort()[index]))
    throw new Error("review_evidence_binding_invalid");
  const businessHost=new URL(business.website_url).hostname.toLowerCase().replace(/^www\\./,"");
  for(const item of evidenceItems){
    const evidenceHost=new URL(item.source_url).hostname.toLowerCase().replace(/^www\\./,"");
    if(evidenceHost!==businessHost)throw new Error("review_evidence_business_mismatch");
  }
  for(const service of services){
    const matching=evidenceItems.filter(item=>service.evidence_refs.includes(item.evidence_ref));
    const independent=new Set(matching.map(item=>item.independence_key));
    const signals=[...new Set(matching.map(item=>item.signal_code))].sort();
    if(independent.size<2||independent.size!==service.evidence_count||
       signals.length!==service.signal_codes.length||signals.some((code,index)=>code!==service.signal_codes[index]))
      throw new Error("review_service_evidence_mismatch");
  }
  const fingerprintInput={services,evidence_items:evidenceItems,business};
  const digest=await crypto.subtle.digest("SHA-256",encoder.encode(canonicalReviewPayload(fingerprintInput)));
  const fingerprint=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
  if(fingerprint!==packet.score_fingerprint)throw new Error("review_score_fingerprint_invalid");
  return {review_status:"REVIEW_REQUIRED",score_fingerprint:fingerprint,services,evidence_items:evidenceItems,
    business,required_evidence_refs:refs,outreach_authorized:false,crm_writes:0,emails_sent:0};
}
export function clientMetadata(env) {
  return {client_id:env.REVIEW_CLIENT_ID,client_name:"Webactueel Commercial Review (staging)",
    redirect_uris:[env.PUBLIC_ORIGIN+"/callback"],grant_types:["authorization_code"],response_types:["code"],
    token_endpoint_auth_method:"none",scope:"sites:read "+REVIEW_SCOPE};
}
