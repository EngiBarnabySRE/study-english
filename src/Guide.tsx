import {ArrowRight,BookOpen,ChartNoAxesColumn,ChevronDown,ClipboardCheck,Layers,LibraryBig,MessagesSquare,NotebookPen,
  PenLine,Settings2,Users,type LucideIcon} from 'lucide-react'
import type {Course,Intent,Overview} from './Today'
import './welcome.css'

type Part={id:string,icon:LucideIcon,title:string,purpose:string,text:string[],list?:[string,string][],
  open:string,to:Course,intent?:Intent}

function parts(d:Overview):Part[]{
  return [
    {id:'cards',icon:Layers,title:'Карточки',purpose:'Запомнить новые слова',to:'cards',open:'К карточкам',
      text:['На карточке фраза с выделенным словом. Вспомни, что оно значит, открой ответ и оцени себя. От оценки зависит, когда слово вернётся.'],
      list:[['Снова','не получилось вспомнить'],['Трудно','получилось, но с усилием'],['Хорошо','ответ пришёл уверенно'],['Легко','ответ пришёл сразу'],
        ['Уже знаю','слово знакомо и больше не появится, дневной лимит не тратится']]},
    {id:'drills',icon:PenLine,title:'Тренировка слов',purpose:'Научиться самостоятельно доставать слова из памяти',to:'drills',open:'К тренировке',
      text:['Карточка учит узнавать слово, а здесь его нужно вспомнить и написать. Есть 14 видов заданий, темы, уровни и свои наборы.'],
      list:[['Легко','выбрать перевод или слово, найти пары, узнать на слух'],['Средне','собрать слово или предложение, подобрать точное слово'],
        ['Сложно','написать по переводу, заполнить пропуск, записать под диктовку'],['По шагам','приложение само подбирает сложность для каждого слова'],
        ['Напиши по памяти','слова, которые уже хорошо вспоминаются на карточках']]},
    {id:'course',icon:BookOpen,title:'Курс грамматики',purpose:'Разобраться в правилах по порядку',to:'course',open:'К курсу',
      text:['В курсе '+d.course.total+' уроков от A1 до B2. После урока тема вернётся ещё пять раз с растущими перерывами.'],
      list:[['Теория','правило по шагам, таблицы и примеры'],['Сравни','похожие фразы и разница между ними'],['Практика','задания и переводы, ошибки сразу разбираются']]},
    {id:'grammar',icon:NotebookPen,title:'Короткие уроки',purpose:'Быстро освежить одно правило',to:'grammar',open:'К коротким урокам',
      text:['Здесь '+d.grammar.total+' тем: пример, правило и несколько вопросов. Подойдут, когда на полный урок нет времени.']},
    {id:'reading',icon:BookOpen,title:'Чтение',purpose:'Увидеть слова в живом тексте',to:'reading',open:'К чтению',
      text:['Каждый день есть текст на твоём уровне. Ещё можно выбрать рассказ, статью или книгу в библиотеке.',
        'Нажми на подчёркнутое слово, чтобы увидеть перевод. «Сохранить» добавит его в карточки. После текста есть вопросы.']},
    {id:'dialogues',icon:MessagesSquare,title:'Диалоги',purpose:'Подготовиться к разговору',to:'dialogues',open:'К диалогам',
      text:['Сценариев '+d.dialogues.total+', от A1 до B2: кафе, врач, работа, спор, поддержка друга. Выбирай реплики и смотри, почему одна звучит уместнее другой. Диалог можно пройти ещё раз по другой ветке.']},
    {id:'mistakes',icon:ClipboardCheck,title:'Дневник ошибок',purpose:'Исправить то, что не получилось',to:'mistakes',open:'К ошибкам',
      text:['Сюда попадают ошибки из курса, коротких уроков и тренировки слов. Ошибка исчезнет, когда справишься с заданием.']},
    {id:'library',icon:LibraryBig,title:'Наборы и поиск',purpose:'Выбрать, какие слова учить',to:'library',open:'К наборам',
      text:['Слова можно брать по уровню, теме, цели или ситуации. Есть разговорные фразы, фразовые глаголы и поиск. Слова, которые хочется держать вместе, собери в свой набор.']},
    {id:'stats',icon:ChartNoAxesColumn,title:'Прогресс',purpose:'Посмотреть, что изменилось',to:'stats',open:'К прогрессу',
      text:['Графики повторений и тренировки, календарь занятий и награды.']},
    {id:'friends',icon:Users,title:'Друзья',purpose:'Заниматься вместе',to:'friends',open:'К друзьям',
      text:['Отправь приглашение и сравнивай итоги. Друг видит только псевдоним и пять итогов, карточки и ошибки остаются личными.']},
    {id:'settings',icon:Settings2,title:'Настройки',purpose:'Подстроить приложение под себя',to:'settings',open:'К настройкам',
      text:['Здесь выбирают число новых карточек в день, начальный уровень, набор слов и автоматический звук. Напоминание включается в чате с ботом: отправь /remind 09:30.']}
  ]
}

export function Guide({d,go,level}:{d:Overview,go:(to:Course,intent?:Intent)=>void,level:()=>void}){
  return <div className="gd">
    <section className="surface gd-plan">
      <h2>Как заниматься</h2>
      <ol>
        <li><b>Открой «Сегодня».</b> Там план из пяти занятий. Проходить все необязательно: твоя цель на день — {d.goal}, её можно изменить.</li>
        <li><b>Начни с карточек.</b> Сначала повторения, потом новые слова. Хватит и нескольких минут, главное заниматься часто.</li>
        <li><b>Закрепи слова в тренировке.</b> Узнать слово легче, чем вспомнить, поэтому нужны оба упражнения.</li>
        <li><b>Добавь грамматику, текст или диалог.</b> Порядок любой, прогресс сохраняется сразу.</li>
      </ol>
      <button className="gd-level" onClick={level}>Слова слишком простые? Выбери начальный уровень<ArrowRight size={17}/></button>
    </section>
    <h2 className="gd-title">Разделы</h2>
    <div className="surface gd-parts">
      {parts(d).map(p=><details key={p.id} name="guide">
        <summary><span className={'study-icon gd-'+p.id}><p.icon size={20}/></span>
          <span>{p.title}<small>{p.purpose}</small></span><ChevronDown size={18}/></summary>
        <div>
          {p.text.map(t=><p key={t}>{t}</p>)}
          {p.list&&<dl>{p.list.map(([name,what])=><div key={name}><dt>{name}</dt><dd>{what}</dd></div>)}</dl>}
          <button className="link" onClick={()=>go(p.to,p.intent)}>{p.open}<ArrowRight size={16}/></button>
        </div>
      </details>)}
    </div>
  </div>
}
