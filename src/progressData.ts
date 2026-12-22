// Keep date keys in Anki's civil day, independent of the viewer's timezone.
export type ActivityDay = {
  day:string, words:number, added:number, reviews:number, recalled:number, ms:number,
  grammar:number, drills:number, reading:number, dialogues:number
}
export type Training = {
  modes:{name:string, level:1|2|3, memory:boolean, days:[day:string,attempts:number,correct:number][]}[],
  words:[number,number,number], firm:[known:number,written:number]
}
export type History = {
  day:string, days:ActivityDay[], longest:number, mature:number, forecast:number[], grades:number[], training:Training
}
export type Size = 7|30|90|0
export type Metric = 'added'|'words'|'recall'|'time'
const integer=new Intl.NumberFormat('ru-RU')
export const num=(n:number)=>integer.format(n)
const pct=(n:number,all:number)=>all?n*100/all:null
const tenths=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1})
export function percentage(n:number){
  if(n>0&&n<0.1)return '<0,1'
  if(n<100&&n>99.9)return '>99,9'
  return tenths.format(n)
}
const plural=new Intl.PluralRules('ru')
export function quantity(n:number,one:string,few:string,many:string){
  const form=plural.select(n)
  return num(n)+' '+(form==='one'?one:form==='few'?few:many)
}
export const daysLabel=(n:number)=>quantity(n,'день','дня','дней')
export const dateOf=(key:string)=>new Date(key+'T12:00:00Z')
export function shift(key:string,n:number){
  const d=dateOf(key)
  d.setUTCDate(d.getUTCDate()+n)
  return d.toISOString().slice(0,10)
}
const formats={
  day:{day:'numeric',month:'short'}, month:{month:'short'}, week:{weekday:'short'},
  long:{day:'numeric',month:'long'}, full:{day:'numeric',month:'short',year:'numeric'}
} as const
export function label(key:string,format:keyof typeof formats='day'){
  return dateOf(key).toLocaleDateString('ru',{timeZone:'UTC',...formats[format]}).replace(/ г\.$/,'').replace(/\.$/,'')
}
export function duration(ms:number,short=false){
  if(!ms)return '0 мин'
  const minutes=Math.round(ms/60000)
  if(!minutes)return '<1 мин'
  if(minutes<60)return minutes+' мин'
  const h=Math.floor(minutes/60),m=minutes%60
  if(short&&h>=100)return num(Math.round(minutes/60))+' ч'
  if(short&&m)return h+'ч '+m+'м'
  return num(h)+' ч'+(m?' '+m+' мин':'')
}
const empty=():ActivityDay=>({day:'',words:0,added:0,reviews:0,recalled:0,ms:0,grammar:0,drills:0,reading:0,dialogues:0})
export function sum(items:ActivityDay[]){
  const out=empty()
  for(const item of items){
    out.words+=item.words
    out.added+=item.added
    out.reviews+=item.reviews
    out.recalled+=item.recalled
    out.ms+=item.ms
    out.grammar+=item.grammar
    out.drills+=item.drills
    out.reading+=item.reading
    out.dialogues+=item.dialogues
  }
  return out
}
export const value=(item:ActivityDay,m:Metric)=>m==='recall'?pct(item.recalled,item.reviews):
  m==='time'?item.ms:item[m]
export function show(n:number|null,m:Metric,short=false){
  if(n===null)return '—'
  return m==='recall'?percentage(n)+'%':m==='time'?duration(n,short):num(n)
}
export type Bucket={start:string,end:string,record:ActivityDay}
export function series(history:Pick<History,'day'|'days'>,span:Size){
  const {day,days}=history
  const oldest=days[0]?.day||day
  const first=span?shift(day,1-span):oldest
  const items=days.filter(x=>x.day>=first)
  const previous=shift(first,-span)
  const prior=span&&oldest<=previous?sum(days.filter(x=>x.day>=previous&&x.day<first)):null
  const bins:Bucket[]=[]
  let cursor=0
  const monthly=!span&&first.slice(0,7)!==day.slice(0,7)
  const years=Number(day.slice(0,4))-Number(first.slice(0,4))
  const stride=span===90?7:1
  // For longer histories group into months, quarters or years.
  const months=years>12?12:years>3?3:1
  for(let start=first;start<=day;){
    const d=dateOf(start)
    if(monthly)d.setUTCMonth(Math.floor(d.getUTCMonth()/months)*months+months,0)
    else d.setUTCDate(d.getUTCDate()+stride-1)
    const endKey=d.toISOString().slice(0,10)
    const end=endKey>day?day:endKey
    const a=cursor
    while(cursor<items.length&&items[cursor].day<=end)cursor++
    bins.push({start,end,record:sum(items.slice(a,cursor))})
    start=shift(end,1)
  }
  return {first,bins,items,total:sum(items),prior,monthly,months}
}
export function tick(b:Bucket,span:Size,monthly:boolean,months:number){
  if(span===7)return label(b.start,'week')
  if(!monthly)return label(b.start)
  const year=b.start.slice(2,4)
  if(months===12)return b.start.slice(0,4)
  return label(b.start,'month')+' ’'+year
}
export function range(b:Bucket){
  if(b.start===b.end)return label(b.start,'long')
  const sameMonth=b.start.slice(0,7)===b.end.slice(0,7)
  return (sameMonth?Number(b.start.slice(-2)):label(b.start))+' – '+label(b.end,'full')
}
