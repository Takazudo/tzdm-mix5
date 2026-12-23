#!/usr/bin/env node
// Master copy: Takazudo/tzdm-central catalog/central-parts.mjs. The module repositories hold an identical copy in circuit/checks/.
import {readFileSync,writeFileSync,readdirSync,existsSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {execFileSync} from 'node:child_process'
import {join,resolve} from 'node:path'

const LOCK='circuit/central-parts.json'
const SKILLS='.claude/skills'
// These facts describe one module, its purchase or its fit, so they never belong to the shared record.
const MODULE_ONLY=/^(application|procurement|mechanical-fit|selection)/
const partKey=p=>p.manufacturer+' '+p.mpn
const json=(root,...path)=>JSON.parse(readFileSync(join(root,...path),'utf8'))

export function normalise(value){
  if(typeof value==='string')return value.replace(/\btzdm-[a-z0-9-]+:(?=[A-Z])/g,'')
  if(Array.isArray(value))return value.map(normalise)
  if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).filter(k=>!k.startsWith('project')).sort().map(k=>[k,normalise(value[k])]))
  return value
}
export function digest(fact){
  const value=fact.provenance==='DISTRIBUTOR-IDENTITY'?{lcsc:fact.value.lcsc,manufacturer:fact.value.manufacturer,mpn:fact.value.mpn}:fact.value
  return createHash('sha256').update(JSON.stringify(normalise([value,fact.unit,fact.class,fact.provenance,fact.verdict]))).digest('hex').slice(0,16)
}
// A module may add its own sentences after the central conditions, but it may not change them.
const conditions=fact=>fact.provenance==='DISTRIBUTOR-IDENTITY'?'':normalise(typeof fact.conditions==='string'?fact.conditions:JSON.stringify(fact.conditions??''))
const entry=fact=>({digest:digest(fact),conditions:conditions(fact)})
const text=value=>createHash('sha256').update(value).digest('hex').slice(0,16)
const extendsConditions=(own,master)=>own===master||own.startsWith(master&&master+(master.endsWith('.')?' ':'. '))
function difference(master,own){
  if(own.digest!==master.digest)return {local:own.digest,central:master.digest}
  if(!extendsConditions(own.conditions,master.conditions))return {local:text(own.conditions),central:text(master.conditions)}
}
function shorten(ids,recordId){
  const own='fact-'+recordId.replace(/^rec-/,'')+'-'
  if(ids.every(id=>id.startsWith(own)))return id=>id.slice(own.length)
  let common=ids[0]??''
  for(const id of ids)while(!id.startsWith(common))common=common.slice(0,-1)
  const cut=common.lastIndexOf('-')+1
  return id=>id.slice(cut)
}
export function readRecords(root){
  const out=new Map()
  for(const name of readdirSync(join(root,SKILLS)).filter(n=>n.startsWith('component-')).sort()){
    const file=join(root,SKILLS,name,'manifest.json')
    if(!existsSync(file))continue
    const facts=json(root,SKILLS,name,'facts.json').facts
    for(const record of JSON.parse(readFileSync(file,'utf8')).records??[]){
      const own=facts.filter(f=>f.record_id===record.record_id)
      const short=shorten(own.map(f=>f.fact_id),record.record_id)
      out.set(partKey(record),{record:record.record_id,manufacturer:record.manufacturer,mpn:record.mpn,facts:Object.fromEntries(own.map(f=>[short(f.fact_id),entry(f)]))})
    }
  }
  return out
}
const shared=facts=>Object.fromEntries(Object.entries(facts).filter(([name])=>!MODULE_ONLY.test(name)).sort(([a],[b])=>a<b?-1:1))

export function compare(lock,local){
  const errors=[],allowed=new Map(lock.deviations.map(d=>[d.part+' '+d.fact,d])),used=new Set()
  let same=0,absent=0
  if(!lock.parts.length)errors.push('The lock file pins no part')
  for(const d of lock.deviations)if(!d.reason?.trim())errors.push(`${d.part} ${d.fact}: the deviation has no reason`)
  for(const part of lock.parts){
    const key=partKey(part),own=local.get(key)
    if(!own){errors.push(`${key}: pinned, but this repository has no record of it`);continue}
    const notCopied=new Set(part.not_copied)
    for(const [name,master] of Object.entries(part.facts)){
      const actual=own.facts[name],id=key+' '+name
      if(!actual){
        if(notCopied.has(name))absent++
        else errors.push(`${id}: missing here, but the lock file says that it was copied`)
        continue
      }
      if(notCopied.has(name)){errors.push(`${id}: listed as not copied, but it exists here`);continue}
      const found=difference(master,actual)
      if(!found){same++;continue}
      const d=allowed.get(id)
      if(d&&d.local===found.local&&d.central===found.central){used.add(id);continue}
      errors.push(`${id}: differs from the central record ${part.record}`)
    }
  }
  for(const id of allowed.keys())if(!used.has(id))errors.push(`${id}: listed as a deviation, but it does not differ as recorded`)
  return {errors,same,absent}
}
export function pin(central,commit,local,previous){
  const parts=[],deviations=[]
  for(const [key,own] of [...local].sort(([a],[b])=>a<b?-1:1)){
    const master=central.get(key)
    if(!master)continue
    const facts=shared(master.facts)
    const missing=Object.keys(facts).filter(name=>!own.facts[name])
    parts.push({manufacturer:own.manufacturer,mpn:own.mpn,record:master.record,facts,not_copied:missing})
    for(const [fact,expected] of Object.entries(facts)){
      const found=own.facts[fact]&&difference(expected,own.facts[fact])
      if(!found)continue
      const old=previous?.deviations.find(d=>d.part===key&&d.fact===fact&&d.local===found.local&&d.central===found.central)
      deviations.push({part:key,fact,...found,reason:old?.reason??''})
    }
  }
  return {schema_version:1,central:'https://github.com/Takazudo/tzdm-central',commit,parts,deviations}
}
export function assertCentral(source,root){
  if(!source)throw Error('Usage: central-parts.mjs --update <tzdm-central checkout>')
  if(resolve(source)===resolve(root)||!existsSync(join(source,'catalog/hub.json')))throw Error(`${source} is not a tzdm-central checkout`)
}
function selfTest(){
  const fact={fact_id:'f',value:{V:40,project_land:'a'},unit:'V',class:'c',provenance:'p',verdict:'v',conditions:'at 25 C.'}
  const record=facts=>new Map([['Maker X1',{record:'rec-x1',manufacturer:'Maker',mpn:'X1',facts}]])
  const good=entry(fact),bad=entry({...fact,value:{V:36}})
  const lock=pin(record({limits:good,procurement:good}),'c',record({limits:good}))
  const errors=(facts,from=lock)=>compare(from,record(facts)).errors.length
  const differs=pin(record({limits:good}),'c',record({limits:bad}))
  const accepted={...differs,deviations:differs.deviations.map(d=>({...d,reason:'r'}))}
  const partial=pin(record({limits:good,size:good}),'c',record({limits:good}))
  const refuses=(...a)=>{try{assertCentral(...a);return false}catch{return true}}
  const cases=[
    ['equal records pass',errors({limits:good})===0],
    ['a changed value is found',errors({limits:bad})===1],
    ['a changed condition is found',errors({limits:entry({...fact,conditions:'at 85 C.'})})===1],
    ['an added remark passes',errors({limits:entry({...fact,conditions:'at 25 C. This module stays below.'})})===0],
    ['an extended condition is found',!extendsConditions('at 25 C to 85 C','at 25 C')&&!extendsConditions('at 25 C.5','at 25 C.')&&extendsConditions('at 25 C. Remark.','at 25 C')],
    ['a missing record is found',compare(lock,new Map()).errors.length===1],
    ['a missing fact is found',errors({ratings:good})===1],
    ['a fact that was never copied passes',errors({limits:good},partial)===0],
    ['a fact copied later needs a new lock',errors({limits:good,size:good},partial)===1],
    ['a module footprint name is ignored',entry({...fact,value:{V:40,project_land:'b'}}).digest===good.digest],
    ['a deviation needs a reason',errors({limits:bad},differs)===1],
    ['a deviation with a reason passes',errors({limits:bad},accepted)===0],
    ['a stale deviation is found',errors({limits:good},accepted)===1],
    ['purchase facts are not pinned',!('procurement' in lock.parts[0].facts)],
    ['an empty lock fails',compare({parts:[],deviations:[]},new Map()).errors.length===1],
    ['an update without a path is refused',refuses(undefined,'/a')],
    ['a module is refused as the source',refuses('/a','/a')]
  ]
  const failed=cases.filter(([,ok])=>!ok)
  for(const [name] of failed)console.error('SELF-TEST FAILED: '+name)
  if(failed.length)process.exit(1)
  return cases.length
}
if(import.meta.main){
  const tests=selfTest(),root=process.cwd(),args=process.argv.slice(2)
  if(args[0]==='--update'){
    assertCentral(args[1],root)
    const source=resolve(args[1])
    const git=(...a)=>execFileSync('git',['-C',source,...a],{encoding:'utf8'}).trim()
    if(git('status','--porcelain','--',SKILLS))throw Error('The central checkout has uncommitted evidence changes')
    const lock=pin(readRecords(source),git('rev-parse','HEAD'),readRecords(root),existsSync(join(root,LOCK))?json(root,LOCK):undefined)
    writeFileSync(join(root,LOCK),JSON.stringify(lock,null,2)+'\n')
    console.log(`Pinned ${lock.parts.length} parts at central ${lock.commit.slice(0,7)}. Deviations without a reason: ${lock.deviations.filter(d=>!d.reason).length}`)
  }else if(args[0]==='--self-test')console.log(`PASS: ${tests} self-tests`)
  else if(args.length&&args[0]!=='--check')throw Error('Usage: central-parts.mjs [--check | --self-test | --update <tzdm-central checkout>]')
  else{
    const lock=json(root,LOCK),result=compare(lock,readRecords(root))
    for(const e of result.errors)console.error('ERROR: '+e)
    console.log(`${result.errors.length?'FAIL':'PASS'}: ${lock.parts.length} shared parts against central ${lock.commit.slice(0,7)}; ${result.same} facts equal, ${lock.deviations.length} accepted deviations, ${result.absent} central facts not copied here; ${tests} self-tests`)
    console.log('SCOPE: offline comparison with the pinned digests. It does not read the central repository, so newer central changes are not reported.')
    if(result.errors.length)process.exit(1)
  }
}
