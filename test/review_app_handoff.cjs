// Exercise the actual packaged script against an isolated host bridge.
// This does not claim that a real Codex host has started a model turn.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(require('node:path').join(__dirname,'../orchestrator_core/review_app.html'),'utf8');
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const completed = {status:'complete',run_id:'verified-run',root:'Tickets/Ready/story.md',work_items:['story.md'],plans:['plan.md'],completion_notice:'Native Agile backlog refinement completed. This notification is not permission to publish or implement.'};
const review = {status:'review_required',run_id:'verified-run',revision:'approved-exact-revision',stage:'drafts',documents:[{path:'story.md',title:'Story',type:'User Story',body:'Hello',content:'Hello',proposed:true}],schema:{properties:{decision:{}}}};
function hostFixture({message=true,outcome=completed,reject=false}={}){
  const elements = new Map(), calls = [];
  class Element {
    constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.style={};this.value='';this.disabled=false;}
    set id(value){elements.set(value,this);}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this.children=children;}
    setAttribute() {}
    addEventListener() {}
  }
  const get=id=>{if(!elements.has(id))elements.set(id,new Element('div'));return elements.get(id);};
  let listener;
  const host={postMessage(messageEnvelope){
    calls.push(messageEnvelope);
    if(!messageEnvelope.id)return;
    const method=messageEnvelope.method;
    const result=method==='ui/initialize'?{hostCapabilities:message?{message:{text:{}}}:{}}:method==='tools/call'?{structuredContent:outcome}:method==='ui/message'&&reject?{isError:true}:{};
    queueMicrotask(()=>listener({source:host,data:{jsonrpc:'2.0',id:messageEnvelope.id,result}}));
  }};
  const sandbox={window:{parent:host,addEventListener:(name,fn)=>{listener=fn;}},document:{getElementById:get,createElement:tag=>new Element(tag),createTextNode:value=>value,documentElement:{scrollHeight:200},body:new Element('body')},ResizeObserver:class{observe(){}},setTimeout,clearTimeout,console,completed,review};
  const context=vm.createContext(sandbox);
  vm.runInContext(source,context);
  const evaluate=script=>vm.runInContext(script,context);
  const sends=()=>calls.filter(x=>x.method==='ui/message');
  return {evaluate,sends,get,calls};
}
(async()=>{
  const f=hostFixture();
  await new Promise(resolve=>setImmediate(resolve));
  f.evaluate('show(review)');
  assert.equal(f.sends().length,0);
  await f.evaluate('decide({decision:"approve"})');
  assert.equal(f.sends().length,1);
  assert.equal(f.sends()[0].params.role,'user');
  assert.equal(f.sends()[0].params.content[0].text,completed.completion_notice);
  assert.equal(f.calls.filter(x=>x.method==='tools/call').length,1);
  await f.evaluate('forwardCompletion(completed)');
  f.evaluate('show(completed)');
  assert.equal(f.sends().length,1);
  const hydration=hostFixture();
  await new Promise(resolve=>setImmediate(resolve));
  hydration.evaluate('show(completed)');
  assert.equal(hydration.sends().length,0,'completed re-entry must not create another model turn');
  const unsupported=hostFixture({message:false});
  await new Promise(resolve=>setImmediate(resolve));
  unsupported.evaluate('show(review)');
  await unsupported.evaluate('decide({decision:"approve"})');
  assert.equal(unsupported.sends().length,0);
  assert.match(unsupported.get('terminal-handoff').children[1].textContent,/If the chat does not continue/);
  const failed=hostFixture({reject:true});
  await new Promise(resolve=>setImmediate(resolve));
  failed.evaluate('show(review)');
  await failed.evaluate('decide({decision:"approve"})');
  assert.equal(failed.sends().length,1);
  assert.match(failed.get('status').textContent,/could not be confirmed/);
  await failed.evaluate('forwardCompletion(completed)');
  assert.equal(failed.sends().length,1);
  for(const outcome of [{status:'cancelled',run_id:'verified-run'},{status:'blocked',run_id:'verified-run',reason:'Missing source'}]){
    const terminal=hostFixture({outcome});
    await new Promise(resolve=>setImmediate(resolve));
    terminal.evaluate('show(review)');
    await terminal.evaluate('decide({decision:"approve"})');
    assert.equal(terminal.sends().length,0);
  }
  console.log('MCP Apps completion bridge: final decision, replay, hydration, unsupported host, rejection and non-complete outcomes passed.');
})().catch(error=>{console.error(error);process.exitCode=1});
