import {useState} from 'react'
import {ArrowRight, AudioLines, Blocks, CaseLower, Check, ChevronRight, ClipboardList, Ear, Keyboard, Languages,
  Layers, Link2, ListChecks, MoveHorizontal, PenLine, Puzzle, RotateCcw, Scale, Shuffle, TextCursorInput} from 'lucide-react'
import {Drawing} from './Library'
import {Speak} from './Speak'
import {count, levels, stages, wordCount, type Block, type Level, type Menu, type Mode, type Progress, type Section,
  type Setup, type Size} from './drill-types'

export const icons:Record<Mode,typeof Ear> = {
  meaning:Languages, choice:ListChecks, pairs:Link2, listen:Ear, insert:Puzzle, letters:CaseLower, nuance:Scale,
  build:Blocks, reverse:MoveHorizontal, gap:TextCursorInput, phrase:Keyboard, spell:AudioLines, dictation:AudioLines,
  translate:PenLine
}

/** Three dots: recognised, recalled with support, written without help. */
export function Steps({step, known}:{step:number, known?:boolean}) {
  const label = known ? 'Уже знаю' : stages[step]
  return <span className="dr-steps" role="img" aria-label={label} title={label}>
    {[1,2,3].map(n=><i key={n} className={known||step>=n?'on':''}/>)}
  </span>
}

function Bar({p, name}:{p:Progress, name:string}) {
  return <progress className="dr-bar" aria-label={'Освоено · '+name} max={100} value={p.percent}/>
}

export function SetupForm({setup, change, block}:{setup:Setup, change:(s:Setup)=>void, block?:boolean}) {
  const notes = [
    'Приложение само подбирает сложность для каждого слова. Новые сначала узнаёшь, знакомые пишешь.',
    'Узнать слово среди вариантов, на слух или в паре.',
    'Собрать слово или фразу, выбрать точное слово.',
    'Написать самостоятельно: по переводу, в пропуск, под диктовку.'
  ]
  return <div className="dr-setup">
    <div className="dr-toggle" role="group" aria-label="Сложность">
      {levels.map((name,i)=><button type="button" key={name} aria-pressed={setup.level===i}
        onClick={()=>change({...setup, level:i as Level})}>{name}</button>)}
    </div>
    <p>{notes[setup.level]}</p>
    {!block&&<div className="line"><span>Заданий</span>
      <div className="dr-toggle dr-sizes" role="group" aria-label="Число заданий">
        {([5,10,20] as Size[]).map(n=><button type="button" key={n} aria-pressed={n===setup.size}
          onClick={()=>change({...setup, size:n})}>{n}</button>)}
      </div>
    </div>}
  </div>
}

export function Home({menu, busy, setup, change, tab, pick, quick, recall, resume, section, show}:{
  menu:Menu, busy:boolean, setup:Setup, change:(s:Setup)=>void, tab:string, pick:(tab:string)=>void,
  quick:()=>void, recall:()=>void, resume:()=>void, section:(key:string)=>void, show:(screen:'modes'|'errors')=>void
}) {
  const shelf = menu.sections.find(s=>s.key===tab) ?? menu.sections[0]
  const [attempts, correct] = menu.today
  const [firm, written] = menu.firm
  const learned = menu.words.reduce((a,b)=>a+b, 0)
  return <>
    {menu.session&&!menu.session.done&&<button className="dr-resume" disabled={busy} onClick={resume}>
      <span>Продолжить · {menu.session.number} из {menu.session.total}<small>{menu.session.label}</small></span><ChevronRight/>
    </button>}
    <section className="surface dr-start">
      <h2>Быстрая тренировка</h2>
      <p>{menu.seen?'Слова, которые уже есть в твоих повторениях, вперемешку.':'Слова из текущего набора вперемешку.'}</p>
      <SetupForm setup={setup} change={change}/>
      <button className="primary" disabled={busy} onClick={quick}><Shuffle size={18}/>Начать</button>
    </section>
    <section className="surface dr-start dr-recall">
      <h2>Напиши по памяти</h2>
      {firm>0?<>
        <p>Ты уже хорошо узнаёшь на карточках {wordCount(firm)}. Следующий шаг — увидеть перевод и написать слово без подсказок.</p>
        <div><div className="line"><span>Получилось написать</span><b>{written} из {firm}</b></div>
          <progress className="dr-bar" aria-label="Получилось написать" max={firm} value={written}/></div>
        <button className="secondary" disabled={busy} onClick={recall}><PenLine size={18}/>Писать {count(Math.min(setup.size, firm),'слово','слова','слов')}</button>
      </>:<p>Здесь появятся слова, которые ты уже уверенно узнаёшь. Их карточки возвращаются раз в неделю или реже. Пока таких нет.</p>}
    </section>
    {learned>0&&<dl className="surface dr-stats">
      {menu.words.map((n,i)=><div key={i}><dt>{stages[i+1]}</dt><dd>{n.toLocaleString('ru')}</dd></div>)}
      <div><dt>Верно сегодня</dt><dd>{attempts?correct+'/'+attempts:'0'}</dd></div>
    </dl>}
    <div className="surface dr-list">
      {menu.errors>0&&<button disabled={busy} onClick={()=>show('errors')}>
        <span className="dr-symbol dr-warn"><RotateCcw size={20}/></span>
        <span>Повтор ошибок<small>{count(menu.errors,'задание','задания','заданий')}</small></span><ChevronRight size={18}/>
      </button>}
      <button disabled={busy} onClick={()=>show('modes')}>
        <span className="dr-symbol"><ClipboardList size={20}/></span>
        <span>Один вид заданий<small>{count(menu.modes.length,'вид','вида','видов')} на выбор{menu.audio?', есть на слух':''}</small></span>
        <ChevronRight size={18}/>
      </button>
    </div>
    <h2 className="dr-heading">Разделы</h2>
    <div className="dr-tabs" role="group" aria-label="Разделы">
      {menu.sections.map(s=><button key={s.key} aria-pressed={s===shelf} onClick={()=>pick(s.key)}>{s.name}</button>)}
    </div>
    {shelf&&<div className="topic-grid">
      {shelf.items.map(item=><button key={item.key} className="topic" disabled={busy} onClick={()=>section(item.key)}>
        <span className="tile-art">{item.icon?<Drawing id={item.icon} size={36}/>:<span className="group-mark"><Layers size={20}/></span>}
          <b className="dr-percent">{item.percent}%</b></span>
        <span>{item.name}</span>
        <small>{wordCount(item.count)}</small>
        <Bar p={item} name={item.name}/>
      </button>)}
    </div>}
  </>
}

const PAGE = 20
export function SectionScreen({data, busy, setup, change, open, start}:{
  data:Section, busy:boolean, setup:Setup, change:(s:Setup)=>void, open:(block:number)=>void, start:()=>void
}) {
  const total = data.blocks.length
  // Start the list near the current block. A big section has hundreds of them.
  const [from, moveFrom] = useState(Math.max(0, Math.min((data.next ?? 1)-3, total-PAGE)))
  const [to, moveTo] = useState(from+PAGE)
  return <>
    <section className="surface dr-start">
      <div className="dr-title">{data.icon&&<Drawing id={data.icon} size={48}/>}
        <div><h2>{data.name}</h2><p>{wordCount(data.count)} · {count(total,'блок','блока','блоков')} · освоено {data.percent}%</p></div>
      </div>
      <Bar p={data} name={data.name}/>
      <button className="primary" disabled={busy} onClick={()=>open(data.next ?? 1)}>
        {data.next ? (data.steps.some(Boolean)?'Продолжить':'Начать')+' · блок '+data.next : 'Повторить с первого блока'}<ArrowRight size={18}/>
      </button>
      <details className="dr-mixed"><summary>Тренировка по всему разделу<ChevronRight size={18}/></summary>
        <SetupForm setup={setup} change={change}/>
        <button className="secondary" disabled={busy} onClick={start}><Shuffle size={18}/>Начать вперемешку</button>
      </details>
    </section>
    {from>0&&<button className="dr-repeat" onClick={()=>moveFrom(Math.max(0, from-PAGE))}>Предыдущие блоки</button>}
    <div className="surface dr-list dr-blocks">
      {data.blocks.slice(from, to).map(b=>{
        const done = b.done===b.count
        return <button key={b.number} disabled={busy} onClick={()=>open(b.number)} aria-current={b.number===data.next||undefined}>
          <span className={'dr-symbol'+(done?' dr-done':'')}>{done?<Check size={20} aria-label="Пройден"/>:b.number}</span>
          <span><span lang="en">{b.words}…</span>
            <small>{b.level&&b.level+' · '}{wordCount(b.count)}{b.percent>0&&!done&&' · '+b.percent+'%'}</small>
          </span><ChevronRight size={18}/>
        </button>
      })}
    </div>
    {to<total&&<button className="dr-repeat" onClick={()=>moveTo(to+PAGE)}>Следующие блоки</button>}
  </>
}

export function BlockScreen({data, busy, setup, change, start}:{
  data:Block, busy:boolean, setup:Setup, change:(s:Setup)=>void, start:()=>void
}) {
  return <>
    <p className="dr-lead">Прочитай и послушай слова, потом закрепи их в заданиях. Нажми на слово, чтобы увидеть пример.</p>
    <div className="surface dr-words">
      {data.words.map(w=><details key={w.id}>
        <summary>
          <Speak src={w.audio} label={'Послушать «'+w.word+'»'}/>
          <span><b lang="en">{w.word}</b>{w.ipa&&<i lang="en">/{w.ipa}/</i>}<small>{w.meaning}</small></span>
          <Steps step={w.step} known={w.known}/>
        </summary>
        <div className="dr-example"><p lang="en">{w.example}</p><Speak src={w.exampleAudio} label="Послушать пример"/></div>
      </details>)}
    </div>
    <section className="surface dr-start">
      <SetupForm setup={setup} change={change} block/>
      <button className="primary" disabled={busy||data.words.every(w=>w.known)} onClick={start}>Тренировать блок<ArrowRight size={18}/></button>
      {data.words.every(w=>w.known)&&<p>Все слова этого блока отмечены «Уже знаю».</p>}
    </section>
  </>
}

export function ModesScreen({menu, busy, source, select, setup, change, start}:{
  menu:Menu, busy:boolean, source:string, select:(key:string)=>void, setup:Setup, change:(s:Setup)=>void, start:(mode:Mode)=>void
}) {
  return <>
    <div className="dr-setup">
      <label>Какие слова тренировать
        <select value={source} onChange={e=>select(e.target.value)}>
          {menu.seen>0&&<option value="seen">Уже начатые · {menu.seen}</option>}
          {menu.sections.map(s=><optgroup key={s.key} label={s.name}>
            {s.items.map(i=><option key={i.key} value={i.key}>{i.key===menu.active?'Сейчас · ':''}{i.name} · {i.count}</option>)}
          </optgroup>)}
        </select>
      </label>
      <div className="line"><span>Заданий</span>
        <div className="dr-toggle dr-sizes" role="group" aria-label="Число заданий">
          {([5,10,20] as Size[]).map(n=><button key={n} aria-pressed={n===setup.size} onClick={()=>change({...setup, size:n})}>{n}</button>)}
        </div>
      </div>
    </div>
    {([1,2,3] as const).map(level=>{
      const modes = menu.modes.filter(m=>m.level===level)
      return modes.length>0&&<section key={level}><h2 className="dr-heading">{levels[level]}</h2>
        <div className="surface dr-list">{modes.map(m=>{
          const Icon = icons[m.key]
          return <button key={m.key} disabled={busy} onClick={()=>start(m.key)}>
            <span className="dr-symbol"><Icon size={20}/></span>
            <span>{m.name}<small>{m.note}{m.attempts>0&&<><br/>Верно {m.correct} из {m.attempts}</>}</small></span>
            <ChevronRight size={18}/>
          </button>
        })}</div></section>
    })}
  </>
}

export function ErrorsScreen({menu, busy, start, home}:{
  menu:Menu, busy:boolean, start:(mode?:Mode)=>void, home:()=>void
}) {
  const modes = menu.modes.filter(m=>m.errors>0)
  if (!modes.length) return <section className="surface dr-finish">
    <h2>Ошибок для повтора нет</h2><p>Здесь появятся задания, в которых ты ошибёшься.</p>
    <button className="primary" disabled={busy} onClick={home}>К тренировке</button>
  </section>
  return <>
    <p className="dr-lead">Верный ответ убирает задание из списка. Можно повторить всё вместе или один вид заданий.</p>
    <button className="primary" disabled={busy} onClick={()=>start()}><RotateCcw size={18}/>Повторить вместе · {menu.errors}</button>
    <div className="surface dr-list">{modes.map(m=>{
      const Icon = icons[m.key]
      return <button key={m.key} disabled={busy} onClick={()=>start(m.key)}>
        <span className="dr-symbol"><Icon size={20}/></span>
        <span>{m.name}<small>{count(m.errors,'задание','задания','заданий')}</small></span><ChevronRight size={18}/>
      </button>
    })}</div>
  </>
}
