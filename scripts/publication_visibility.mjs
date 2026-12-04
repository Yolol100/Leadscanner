#!/usr/bin/env node
// Diagnostic only. No live browser navigation, external assets or JavaScript.
// Captured HTML is processed in memory; no screenshots, files, raw logs or PII.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {readFileSync} from 'node:fs';

const VIEWS = [{width:390,height:844}, {width:1440,height:900}];
const MAX_HTML = 1_000_000;
const LIMIT = 5;

async function observe(browser, input, viewport) {
  let context;
  try {
    context = await browser.newContext({viewport, javaScriptEnabled:false, offline:true,
      serviceWorkers:'block', acceptDownloads:false, reducedMotion:'reduce'});
    await context.route('**/*', route => route.abort('blockedbyclient'));
    await context.routeWebSocket('**/*', route => route.close());
    const page = await context.newPage();
    await page.setContent('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \x27none\x27; style-src \x27unsafe-inline\x27; form-action \x27none\x27; base-uri \x27none\x27"><body></body>',
      {waitUntil:'domcontentloaded',timeout:5000});
    return await page.evaluate(({html,email}) => {
      // Parse in an inert document and copy a strict static element/attribute
      // allowlist. No source URL, script, frame, image resource, meta refresh,
      // base, form action or arbitrary navigation is transferred.
      const source = new DOMParser().parseFromString(html, 'text/html');
      const safe = new Set(('address article aside b blockquote br button caption code dd details div dl dt em figcaption figure footer h1 h2 h3 h4 h5 h6 header hr i label li main nav ol p pre section small span strong sub summary sup table tbody td th thead tr u ul a img').split(' '));
      const omit = new Set(['script','style','template','noscript','iframe','frame','object','embed','svg','math','head','meta','link','base','textarea','select']);
      const attrs = ['id','class','style','hidden','inert','aria-hidden','open','role','dir','lang','width','height','colspan','rowspan'];
      let nodes=0;
      const copyAttrs = (from,to) => {
        for(const key of attrs) if(from.hasAttribute(key)) to.setAttribute(key,from.getAttribute(key));
      };
      copyAttrs(source.documentElement, document.documentElement);
      copyAttrs(source.body, document.body);
      let cssBytes=0;
      for(const rule of source.querySelectorAll('style')) {
        const css=rule.textContent || '';
        cssBytes+=css.length;
        if(cssBytes>150000) throw Error('snapshot_css_limit');
        const style=document.createElement('style');
        style.textContent=css;
        document.head.append(style);
      }
      function copy(node, parent, depth) {
        if(++nodes>25000 || depth>80) throw Error('snapshot_node_limit');
        if(node.nodeType===Node.TEXT_NODE) {
          parent.append(document.createTextNode(node.nodeValue || ''));
          return;
        }
        if(node.nodeType!==Node.ELEMENT_NODE) return;
        const tag=node.localName;
        if(omit.has(tag)) return;
        // An unknown element is not trusted as publication evidence.
        if(!safe.has(tag)) return;
        const out=document.createElement(tag);
        copyAttrs(node,out);
        if(tag==='a') {
          const href=node.getAttribute('href') || '';
          if(/^mailto:/i.test(href)) out.setAttribute('href',href);
        }
        // No image src/srcset, inline event handler or other external resource.
        parent.append(out);
        for(const child of node.childNodes) copy(child,out,depth+1);
      }
      for(const child of source.body.childNodes) copy(child,document.body,0);
      const target=email.toLowerCase();
      const emailPattern=/(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,63}(?![a-z0-9_+-]|\.[a-z0-9])/gi;
      const ancestorVisible = (element, text=false) => {
        for(let el=element;el;el=el.parentElement) {
          if(el.hidden || el.inert || el.getAttribute('aria-hidden')==='true') return false;
          const style=getComputedStyle(el);
          if(style.display==='none' || style.visibility!=='visible' || Number(style.opacity)===0 ||
             style.contentVisibility==='hidden' || (style.clipPath && style.clipPath!=='none') ||
             (style.clip && style.clip!=='auto')) return false;
          if(text && (parseFloat(style.fontSize)===0 || style.color==='rgba(0, 0, 0, 0)' ||
                      style.color==='transparent')) return false;
        }
        return true;
      };
      const usableRect = rect => rect.width>0 && rect.height>0 && rect.right>0 &&
          rect.left<innerWidth && rect.bottom>0 &&
          rect.top<Math.max(innerHeight,document.documentElement.scrollHeight);
      const rangeVisible = (node,start,end) => {
        if(!node.parentElement || !ancestorVisible(node.parentElement,true)) return false;
        const r=document.createRange();
        r.setStart(node,start); r.setEnd(node,end);
        return Array.from(r.getClientRects()).some(usableRect);
      };
      const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
      let textVisible=false, linkVisible=false, node;
      while((node=walker.nextNode())) {
        const value=node.nodeValue || '';
        emailPattern.lastIndex=0;
        for(const match of value.matchAll(emailPattern)) {
          if(match[0].toLowerCase()===target && rangeVisible(node,match.index,match.index+match[0].length))
            textVisible=true;
        }
        const link=node.parentElement?.closest('a[href]');
        if(link && value.trim() && rangeVisible(node,0,value.length)) {
          const href=link.getAttribute('href') || '';
          let address='';
          try {address=decodeURIComponent(href.slice(7).split('?')[0]).trim().toLowerCase();} catch {}
          if(/^mailto:/i.test(href) && address===target) linkVisible=true;
        }
      }
      return {observed:true,textVisible,linkVisible,visible:textVisible||linkVisible};
    }, input);
  } catch {
    return {observed:false,textVisible:false,linkVisible:false,visible:false};
  } finally {if(context) await context.close();}
}

async function observeAll(chromium, inputs) {
  if(!Array.isArray(inputs) || inputs.length>LIMIT || inputs.some(x=>
      !x || typeof x.html!=='string' || Buffer.byteLength(x.html,'utf8')>MAX_HTML ||
      typeof x.email!=='string' || x.email.length>254 ||
      !/^(?:info|contact)@[a-z0-9.-]+\.[a-z]{2,63}$/i.test(x.email)))
    throw Error('snapshot_input_invalid');
  const browser=await chromium.launch({headless:true,args:[
    '--disable-quic','--disable-background-networking',
    '--host-resolver-rules=MAP * ~NOTFOUND',
    '--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp']});
  try {
    const results=[];
    for(const input of inputs) {
      const [mobile,desktop]=await Promise.all(VIEWS.map(v=>observe(browser,input,v)));
      results.push({mobile,desktop});
    }
    return results;
  } finally {await browser.close();}
}

async function main() {
  const mode=process.argv[2], root=process.argv[3];
  if(!['--self-test','--stdin'].includes(mode) || !root) throw Error('snapshot_mode_invalid');
  const require=createRequire(resolve(root,'package.json'));
  const {chromium}=require('playwright');
  if(mode==='--self-test') {
    const email='info@fixture.invalid';
    const rows=[
      {html:'<p>info@fixture.invalid</p><a href="MAILTO:info@fixture.invalid">Mail us</a>',email},
      {html:'<style>.concealed{display:none}</style><p class="concealed">info@fixture.invalid</p><a style="opacity:0" href="mailto:info@fixture.invalid">Mail us</a>',email},
      {html:'<style>@media(max-width:500px){.only-desktop{display:none}}</style><p class="only-desktop">info@fixture.invalid</p>',email},
      {html:'<a href="mailto:info@fixture.invalid?subject=fixture">Contact</a><script>throw 1</script><img src="https://blocked.invalid/pixel">',email},
      {html:'<template>info@fixture.invalid</template><p>info@fixture.invalid.other</p><p style="position:absolute;left:-10000px">info@fixture.invalid</p>',email}
    ];
    const actual=await observeAll(chromium,rows);
    assert(actual.every(x=>x.mobile.observed&&x.desktop.observed));
    assert.deepEqual(actual.map(x=>[x.mobile.visible,x.desktop.visible]),
      [[true,true],[false,false],[false,true],[true,true],[false,false]]);
    assert.equal(actual[3].desktop.textVisible,false);
    assert.equal(actual[3].desktop.linkVisible,true);
    console.log('PUBLICATION_VISIBILITY_FIXTURE=PASS cases=5 viewports=2 isolated_inline_render=true');
    return;
  }
  const raw=readFileSync(0,'utf8');
  if(Buffer.byteLength(raw,'utf8')>6_500_000) throw Error('snapshot_batch_size');
  const result=await observeAll(chromium,JSON.parse(raw));
  // Fixed boolean fields only; no source content or identities.
  process.stdout.write(JSON.stringify(result));
}
main().catch(()=>{console.error('PUBLICATION_VISIBILITY=BLOCKED');process.exitCode=1;});
