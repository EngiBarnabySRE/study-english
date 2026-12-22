import {Fragment, useEffect, useRef, useState} from 'react'
import {ArrowRight, Check, CircleCheck, Delete, RotateCcw, Snail, Volume2, X} from 'lucide-react'
import {Speak, hush, play, useAutoSpeech, useSound} from './Speak'
import {Steps} from './DrillMenu'
import {count, levels, type Question, type Result} from './drill-types'

const instructions:Record<Question['mode'],string> = {
  meaning:'Что значит это слово?',
  choice:'Какое слово подходит по переводу?',
  pairs:'Нажми на слово, потом на его перевод.',
  listen:'Послушай и выбери слово, которое прозвучало.',
  insert:'Какое слово подходит в предложение?',
  letters:'Собери слово из букв.',
  nuance:'Все слова похожи. Какое точно подходит под описание?',
  build:'Нажимай на части по порядку. Ещё одно нажатие вернёт часть вниз.',
  reverse:'Напиши слово или выражение по-английски.',
  gap:'Впиши слово в нужной форме.',
  phrase:'Допиши слово в словосочетании.',
  spell:'Послушай слово и напиши его.',
  dictation:'Послушай предложение и запиши его целиком.',
  translate:'Переведи на английский.'
}
const typed = ['reverse','gap','phrase','spell','dictation','translate']
const heard = ['listen','spell','dictation']
type Act = (action:string, extra?:Record<string,unknown>)=>void

function Player({src}:{src:string}) {
  const sound = useSound()
  const on = (slow:boolean) => sound?.src===src&&sound.slow===slow&&sound.state!=='failed'
  return <div className="dr-player">
    <button type="button" className={on(false)?'on':''} aria-label="Послушать" onClick={()=>on(false)?hush():play(src)}><Volume2 size={34}/></button>
    <button type="button" className={'dr-slow'+(on(true)?' on':'')} aria-label="Послушать медленно"
      onClick={()=>on(true)?hush():play(src, true)}><Snail size={24}/></button>
    {sound?.src===src&&sound.state==='failed'&&<small role="alert">Звук не загрузился. Проверь связь и нажми ещё раз.</small>}
  </div>
}

function Filled({sentence, word}:{sentence:string, word?:string}) {
  const [before, after] = sentence.split('___')
  return <div className="dr-sentence" lang="en">{before}{word?<b>{word}</b>:<span className="dr-gap" aria-label="пропуск"/>}{after}</div>
}

function Pairs({q, busy, act}:{q:Question, busy:boolean, act:Act}) {
  const words = q.words!, meanings = q.meanings!
  const [match, link] = useState<(number|null)[]>(words.map(()=>null))
  const [active, choose] = useState<number|null>(0)
  const checked = q.correct!==undefined
  if (checked) return <div className="dr-matched">{words.map((w,i)=><div key={w} className={q.pairs![i]?'dr-good':'dr-bad'}>
    {q.pairs![i]?<Check size={18} aria-label="Верно"/>:<X size={18} aria-label="Ошибка"/>}
    <span><b lang="en">{w}</b> — {meanings[q.key![i]]}</span></div>)}</div>
  function pick(meaning:number) {
    if (active===null) return
    const next = match.map((m,i)=>i===active?meaning:m===meaning?null:m)
    // One word and one translation left over make the last pair.
    const free = next.flatMap((m,i)=>m===null?[i]:[])
    if (free.length===1) next[free[0]] = meanings.findIndex((_,i)=>!next.includes(i))
    link(next)
    const rest = next.indexOf(null)
    choose(rest<0?null:rest)
  }
  return <>
    <div className="dr-pairs">
      <div>{words.map((w,i)=><button type="button" key={w} lang="en" disabled={busy} aria-pressed={active===i}
        className={match[i]===null?'':'dr-pair-'+i} onClick={()=>{link(match.map((m,j)=>j===i?null:m));choose(i)}}>{w}</button>)}</div>
      <div>{meanings.map((m,i)=><button type="button" key={m} disabled={busy||active===null&&!match.includes(i)}
        className={match.includes(i)?'dr-pair-'+match.indexOf(i):''} onClick={()=>pick(i)}>{m}</button>)}</div>
    </div>
    <button type="button" className="primary" disabled={busy||match.includes(null)} onClick={()=>act('answer',{answer:match})}>Проверить</button>
  </>
}

function Bits({q, busy, parts, arrange}:{q:Question, busy:boolean, parts:number[], arrange:(p:number[])=>void}) {
  const letters = q.mode==='letters'
  return <div className={letters?'dr-letters':''}>
    <div className="dr-bits dr-tray" lang="en">
      {!parts.length&&<small lang="ru">{letters?'Здесь появится слово':'Здесь появится предложение'}</small>}
      {parts.map(i=><button type="button" key={i} disabled={busy} onClick={()=>arrange(parts.filter(x=>x!==i))}>{q.parts![i]}</button>)}
      {letters&&parts.length>0&&<button type="button" className="dr-back" aria-label="Убрать последнюю букву" disabled={busy}
        onClick={()=>arrange(parts.slice(0,-1))}><Delete size={20}/></button>}
    </div>
    <div className="dr-bits" lang="en">
      {q.parts!.map((s,i)=><button type="button" key={i} disabled={busy||parts.includes(i)} className={parts.includes(i)?'dr-used':''}
        onClick={()=>arrange([...parts,i])}>{s}</button>)}
    </div>
  </div>
}

function Answer({q, given}:{q:Question, given:string}) {
  const checked = q.correct!==undefined
  const card = q.card
  const words = q.target!.split(' ')
  const wrote = typed.includes(q.mode)||q.mode==='build'||q.mode==='letters'
  const phrase = q.mode==='dictation'||q.mode==='build'||q.mode==='translate'
  const own = q.answer||given
  // The right option and the filled sentence are already on the screen.
  const shown = !!q.options
  const filled = q.sentence?.replace('___', q.target!)===card?.example
  return <div className="dr-result" role="status">
    {checked&&<b className={q.correct?'dr-good':'dr-bad'}>{q.correct?<Check size={20}/>:<RotateCcw size={18}/>}
      {q.correct?'Верно':'Ошибка. Вернёмся к ней позже'}</b>}
    {q.note&&<p className="dr-note">{q.note}</p>}
    {wrote&&own&&(!q.correct||q.mode==='translate')&&<div><small>Твой ответ</small><span lang="en">{own}</span></div>}
    {q.mode!=='pairs'&&!shown&&<div className="dr-right"><div><small>{q.mode==='translate'?'Один из вариантов':phrase?'Правильно':'Ответ'}</small>
      <strong lang="en">{q.mode==='dictation'&&!q.correct&&q.missed?.length?
        words.map((w,i)=><Fragment key={i}>{i>0&&' '}<span className={q.missed!.includes(i)?'dr-missed':''}>{w}</span></Fragment>):q.target}</strong></div>
      {!phrase&&<Speak src={card?.audio}/>}
      {phrase&&q.target===card?.example&&<Speak src={card?.exampleAudio}/>}
    </div>}
    {q.compare&&<ul className="dr-compare">{q.compare.map(([word,note])=><li key={word}><b lang="en">{word}</b> — {note}</li>)}</ul>}
    {q.mode!=='pairs'&&card&&<>
      {(phrase||shown||q.mode==='gap'||q.mode==='spell'||q.mode==='phrase')&&!q.compare&&<div className="dr-right">
        <p><b lang="en">{card.word}</b>{card.ipa&&<i lang="en"> /{card.ipa}/</i>} — {card.meaning}</p>
        {shown&&<Speak src={card.audio}/>}</div>}
      {!phrase&&<div className="dr-right"><div>{filled?<small>{q.exampleRu||'Всё предложение'}</small>:<>
          <small>Пример</small><span lang="en">{card.example}</span>{q.exampleRu&&<p>{q.exampleRu}</p>}</>}</div>
        <Speak src={card.exampleAudio} label="Послушать пример"/></div>}
      {phrase&&q.exampleRu&&q.mode!=='translate'&&<p>{q.exampleRu}</p>}
    </>}
    {q.mode==='translate'&&!checked&&<p>Сохранился ли смысл? Другой естественный вариант тоже подходит.</p>}
  </div>
}

export function Task({q, busy, act}:{q:Question, busy:boolean, act:Act}) {
  const [draft, write] = useState('')
  const [parts, arrange] = useState<number[]>([])
  const checked = q.correct!==undefined
  const open = !checked&&!q.revealed
  const writing = typed.includes(q.mode)
  const field = useRef<HTMLInputElement|HTMLTextAreaElement>(null)
  useAutoSpeech(q.audio, q.token, open&&heard.includes(q.mode))
  // A second try starts from the previous answer, so it can be corrected.
  useEffect(()=>{if(q.note&&open)field.current?.focus()},[q.note, open])
  const ready = writing?!!draft.trim():parts.length===q.parts?.length
  const check = () => q.mode==='translate'?act('reveal',{answer:draft}):act('answer',{answer:q.parts?parts:draft})
  const long = q.mode==='dictation'||q.mode==='translate'
  const input = {lang:'en', value:draft, disabled:busy, autoComplete:'off', spellCheck:false, autoCorrect:'off', autoCapitalize:'none',
    'aria-label':'Твой ответ', placeholder:'Ответ по-английски', maxLength:q.mode==='dictation'?300:q.mode==='translate'?400:180}
  return <>
    <section className="surface dr-task">
      <div className="line"><small>Задание {q.number} из {q.total} · {levels[q.level]}</small><small>Верно · {q.score}</small></div>
      <progress aria-label="Выполнено" max={q.total} value={q.number-1+Number(checked)}/>
      <p>{q.mode==='translate'&&!q.translation?'Составь свою фразу с этим словом и сравни её с примером.':instructions[q.mode]}</p>
      {q.prompt&&q.mode!=='pairs'&&<div className="dr-prompt"><h2 lang={q.mode==='meaning'?'en':undefined}>{q.prompt}</h2>
        {q.mode==='meaning'&&<Speak src={q.audio}/>}</div>}
      {heard.includes(q.mode)&&q.audio&&<Player src={q.audio}/>}
      {q.sentence&&<Filled sentence={q.sentence} word={checked?q.target:undefined}/>}
      {q.options&&<div className="dr-options">
        {q.options.map((o,i)=><button type="button" key={o} lang={q.mode==='meaning'?'ru':'en'}
          className={checked&&q.target===o?'dr-good':checked&&q.answer===o?'dr-bad':''}
          onClick={()=>act('answer',{answer:i})} disabled={checked||busy}>{o}
          {checked&&q.target===o&&<Check size={19} aria-label="Верно"/>}{checked&&q.answer===o&&q.target!==o&&<X size={19} aria-label="Твой ответ"/>}</button>)}
      </div>}
      {q.mode==='pairs'&&<Pairs q={q} busy={busy} act={act}/>}
      {q.parts&&open&&<Bits q={q} busy={busy} parts={parts} arrange={arrange}/>}
      {writing&&open&&<form id="answer" onSubmit={e=>{e.preventDefault();if(draft.trim()&&!busy)check()}}>
        {long?<textarea {...input} rows={3} ref={field as React.RefObject<HTMLTextAreaElement>} onChange={e=>write(e.target.value)}
            onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();if(draft.trim()&&!busy)check()}}}/>:
          <input {...input} ref={field as React.RefObject<HTMLInputElement>} onChange={e=>write(e.target.value)} enterKeyHint="done"/>}
      </form>}
      {open&&q.note&&<p className="dr-note" role="status">{q.note}</p>}
      {!open&&<Answer q={q} given={draft||parts.map(i=>q.parts?.[i]).join(q.mode==='letters'?'':' ')}/>}
    </section>
    <div className="actions">
      {checked?<button autoFocus disabled={busy} className="primary" onClick={()=>act('next')}>
        {q.number===q.total?'Итоги':'Дальше'}<ArrowRight size={18}/></button>:
      q.revealed?<div className="dr-rate">
        <button disabled={busy} onClick={()=>act('rate',{correct:false})}>Повторить</button>
        <button className="primary" disabled={busy} onClick={()=>act('rate',{correct:true})}>Получилось</button>
      </div>:<>
        {(writing||q.parts)&&<button className="primary" disabled={busy||(!ready&&q.mode!=='translate')} onClick={check}>
          {q.mode==='translate'&&!draft.trim()?'Показать пример':'Проверить'}</button>}
        {q.mode!=='translate'&&<button disabled={busy} className="dr-repeat" onClick={()=>act('skip')}>
          {heard.includes(q.mode)?'Не могу разобрать':'Не помню'}</button>}
      </>}
    </div>
  </>
}

export function Finish({r, busy, again, errors, leave, place, close}:{
  r:Result, busy:boolean, again?:()=>void, errors:()=>void, leave:()=>void, place:string, close:()=>void
}) {
  const share = r.total?r.score/r.total:0
  return <>
    <section className="surface dr-finish">
      <CircleCheck size={42}/><h2>Верно {r.score} из {r.total}</h2>
      <p>{share===1?'Без ошибок. Можно брать следующие слова.':share>=.7?'Хороший результат. Ошибки ждут в повторе.':'Повтори ошибки сейчас, пока слова свежие.'}</p>
      {r.errors>0&&share<1?<>
        <button className="primary" onClick={errors} disabled={busy}><RotateCcw size={18}/>Повтор ошибок · {r.errors}</button>
        <button className="dr-repeat" onClick={leave} disabled={busy}>{place}</button>
      </>:<button className="primary" onClick={leave} disabled={busy}>{place}<ArrowRight size={18}/></button>}
      {again&&<button className="dr-repeat" onClick={again} disabled={busy}>Ещё раз с этими настройками</button>}
      <button className="dr-repeat" onClick={close}>На главную</button>
    </section>
    {r.words.length>0&&<><h2 className="dr-heading">{count(r.words.length,'слово','слова','слов')} в тренировке</h2>
      <div className="surface dr-words">{r.words.map(w=><div key={w.id} className="dr-word">
        <Speak src={w.audio} label={'Послушать «'+w.word+'»'}/>
        <span><b lang="en">{w.word}</b><small>{w.meaning}</small></span>
        {w.correct?<Check className="dr-good" size={19} aria-label="Верно"/>:<RotateCcw className="dr-bad" size={18} aria-label="Была ошибка"/>}
        <Steps step={w.step}/>
      </div>)}</div>
      <p className="dr-lead">Точки показывают прогресс слова: узнаю, вспоминаю, пишу. Расписание карточек от тренировки не меняется.</p></>}
  </>
}
