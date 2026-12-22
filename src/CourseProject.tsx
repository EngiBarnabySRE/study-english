import {ChevronDown, MessagesSquare} from 'lucide-react'

type Project={title:string,task:string,example:string,check:string}
const projects:Record<string,Project>={
  A105:{
    title:'В первый день в клубе',
    task:'Представься соседу. Скажи, кем работаешь, назови человека рядом с тобой и подскажи, где лежат его вещи. Задай соседу один вопрос.',
    example:'Hi, I’m Alex. I’m a cook. This is my friend Nick. There are two bags under the table. They’re Nick’s. Are you new here too?',
    check:'Проверь, есть ли am или is перед профессией и подходит ли артикль. Слово bags требует are. В вопросе Are you …? порядок меняется.'
  },
  A110:{
    title:'Почему ты сегодня дома?',
    task:'Друг удивился, что тебя нет в офисе. Расскажи, как обычно проходит утро, чем занимаешься сегодня и что тебе в этом нравится.',
    example:'I usually go to the office at eight. Today I’m working from home. My sister is here too. She often helps me. I like having lunch with her.',
    check:'Какой фразой ты отделил сегодняшний день от привычки? Проверь позицию usually, окончание после she и форму местоимения после with.'
  },
  A115:{
    title:'Обед на двоих',
    task:'Ты в кафе. Спроси о двух блюдах, сравни их по цене и выбери одно. Попроси принести ещё и немного воды.',
    example:'How much is the soup? Is the salad cheaper? The soup is the cheapest dish here. I’d like the soup, please. Could we have some water too?',
    check:'Для вопроса о цене подходит how much. После could нужен глагол без to. В просьбе о воде естественно some.'
  },
  A120:{
    title:'Планы на следующие выходные',
    task:'Голосом расскажи другу, где ты был в субботу, почему пришлось поменять планы и куда хочешь поехать в следующий раз. Предложи поехать вместе.',
    example:'I was at the beach on Saturday. It was cold, so I went home early. I didn’t swim. I’m going to visit the lake next weekend. Let’s go together!',
    check:'Проверь формы was и went. В отрицании после didn’t верни swim. Отдели прошедшую субботу от нового намерения.'
  },
  A205:{
    title:'Собери компанию за одним столом',
    task:'В первом кафе мало мест, во втором тише, но дороже. Объясни, хватит ли вашей группе места, и предложи один из вариантов.',
    example:'I know a café near the station. There are very few seats there. The café next door is quieter, but it’s a bit more expensive. It has enough room for everyone. Let’s go there.',
    check:'При первом упоминании кафе достаточно a. Во второй фразе few относится к местам, enough room говорит о пространстве. Сравни quieter и more expensive.'
  },
  A210:{
    title:'Как встретить гостя',
    task:'У тебя в гостях друг. Назови время отправления поезда, место встречи, объясни путь от выхода и напомни об одном правиле.',
    example:'The train arrives at six. I’m meeting you outside the station. Go through the main doors and walk across the square. You don’t have to buy a ticket. I’ll get one for you.',
    check:'Отличи расписание от договорённости и принятого сейчас решения. Don’t have to оставляет выбор, а mustn’t обозначало бы запрет.'
  },
  A215:{
    title:'Что произошло на вокзале?',
    task:'У тебя пропала сумка. Сообщи, что случилось, опиши, чем ты занимался в тот момент, кто тебе помог и как долго ты ждёшь новостей.',
    example:'I’ve lost my bag. I was buying a ticket when I noticed it was gone. A woman helped me. I called the station at ten. I’ve been here for two hours, but nobody has called me yet.',
    check:'Раздели нынешний результат, событие с указанным часом и фон. Длительность ожидания вводит for. С nobody второе отрицание не нужно.'
  },
  A220:{
    title:'Перенос встречи',
    task:'Встреча зависит от погоды. Объясни, что вы сделаете в случае дождя, попроси переслать адрес и пообещай написать, как только всё решится.',
    example:'If it rains, we’ll meet at my place. Could you send everyone the address? Please look it up before you leave. I’ll text you as soon as I know the time.',
    check:'После if, before и as soon as посмотри на форму глагола. В look it up местоимение стоит в середине. Кому именно нужно разослать адрес?'
  },
  A225:{
    title:'Как прошёл твой день',
    task:'Расскажи другу про вчерашний день. Скажи, что тебе показалось скучным, чего ты ждал, что успел сделать дома и в чём вы с другом похожи.',
    example:'Yesterday was a bit boring. I waited for a parcel all day. I did the cleaning, and then I made dinner. It got dark early, and I got tired. I’m not good at cooking. My friend isn’t good at it, and neither am I, so we usually order pizza.',
    check:'Boring говорит о дне, а tired о тебе. Проверь предлог после waited и good. Уборку «делают» через do, ужин через make. После отрицания нужен neither.'
  },
  A230:{
    title:'Как меня найти',
    task:'Пригласи гостя. Назови дату и время, объясни, где стоит дом, и подскажи, что делать, если первый подъезд закрыт. Скажи, что начнёте вовремя.',
    example:'The party is on the fifth of May at seven. My house is between the bank and a small park. There are two doors. One is next to the bank, and the other is behind the house. How far is it from the station? It’s five minutes on foot. We’ll start on time, but at the end of the evening there’s a surprise.',
    check:'Число месяца порядковое, поэтому fifth. Дверей всего две, поэтому вторая the other. On time значит «по расписанию», а at the end ждёт после себя of.'
  },
  B105:{
    title:'Задержка первого рейса',
    task:'Расскажи, как раньше добирался до работы. Опиши одно необычное утро. Дай фон, событие, его более раннюю причину и последствие, которое ощущается сейчас.',
    example:'I used to take the bus to work. Last Friday I was waiting at the stop when a driver offered me a lift. A tree had fallen across the road, so the buses couldn’t get through. I’ve been cycling to work ever since.',
    check:'Найди точку в прошлом, от которой ты вернулся к причине. Что именно продолжается сейчас? Объясни, почему один глагол в Past Perfect, а следующий снова в Past Simple.'
  },
  B110:{
    title:'Почему магазин закрыт?',
    task:'Скажи, что известно точно, что ты только предполагаешь и как изменится план, если магазин останется закрытым. Дай совет другу на его месте.',
    example:'The door was locked at nine. The owner might be ill. I had to order the parts online last time. If the shop is still closed tomorrow, I’ll call first. If I were you, I’d do the same.',
    check:'Отдели наблюдение от догадки. В условии о завтрашнем дне проверь настоящее время. В совете would относится к воображаемой ситуации.'
  },
  B115:{
    title:'Передай просьбу соседей',
    task:'Ты говорил с соседями о ремонте. Передай, кто из них звонил, о чём спросил и что предложил. Вежливо уточни у хозяина квартиры одну деталь.',
    example:'The woman who lives upstairs called me. She asked whether the workers could start later. I told her I’d check. She suggested moving the work to Friday. Could you tell me when the team is coming?',
    check:'После whether и when нужен прямой порядок слов. Сравни told her и suggested moving. Проверь, что по твоему рассказу можно понять, чьё это предложение.'
  },
  B120:{
    title:'Успели бы мы на поезд?',
    task:'Объясни, что вы пытались сделать, ради чего остановились и почему опоздали. Предложи, как можно было избежать такого исхода.',
    example:'We were trying to find the platform. We stopped to ask for directions, but the train had already left. We should have checked the departure board. If we’d checked it earlier, we might have caught the train.',
    check:'Укажи цель остановки. Отдели оценку прошлого от предположения о другом исходе. Что изменится, если вместо might have caught сказать would have caught?'
  },
  B125:{
    title:'Что посоветовать гостю города',
    task:'Гость впервые в твоей стране. Сравни два места, опиши, как там всё выглядит, посоветуй, чего лучше не делать, и скажи, что предпочитаешь ты.',
    example:'The Alps are so beautiful that you’ll want to stay. The lakes look like mirrors. Driving there in winter is dangerous, so you’d better take the train. I prefer small villages to big cities. If you only have a day, I’d rather you visited the old town.',
    check:'После so стоит признак, а за ним that. Горы берут the, а большинство городов нет. После you’d better глагол без to. Driving как подлежащее требует is.'
  },
  B205:{
    title:'Короткий отчёт об инциденте',
    task:'Опиши проблему, сколько времени она нарастала, как её обнаружили и в чём возможная причина. Назови, что будет закончено к завтрашнему утру.',
    example:'We’d been receiving complaints for an hour when the dashboard went blank. A scheduled job had filled the disk. The alert might have gone to the wrong team. We needn’t have restarted the service. We’ll have checked all the alerts by tomorrow morning.',
    check:'В какой фразе у тебя есть факт, а в какой только предположение? Needn’t have restarted означает, что перезапуск состоялся. Для обещания к сроку проверь will have и третью форму.'
  },
  B210:{
    title:'Ремонт и неожиданные расходы',
    task:'Ты отдал машину в сервис. Объясни, кто выполнил работу, о чём ты теперь жалеешь и как другое решение в прошлом изменило бы ситуацию сегодня.',
    example:'I had the brakes checked last week. A faulty part was replaced, but the noise is still there. I wish I’d asked for a second opinion. If I’d gone to a different garage, I might have more money left now.',
    check:'Отличи заказ услуги от самостоятельного ремонта. Укажи, какое событие осталось в прошлом, а какой результат ты воображаешь сейчас.'
  },
  B215:{
    title:'Два письма и один пропущенный адресат',
    task:'Объясни, кого нужно было пригласить на встречу. Отдели воспоминание об отправке письма от уверенности, что ты выполнил просьбу. Осторожно предположи, что произошло.',
    example:'Nora wanted her assistant to be invited too. I remember writing his name, but I don’t remember adding his address. I regret sending the message without checking the list. He seems to have missed the invitation.',
    check:'Кто хотел приглашения и кто должен был его получить? Проверь, где требуется пассив. Объясни, почему после seems стоит to have missed, хотя вывод ты делаешь сейчас.'
  },
  B220:{
    title:'Рекомендация для команды',
    task:'Сравни два способа работы. Передай чужую позицию, выдели группу, к которой относится наблюдение, укажи ограничение данных и предложи осторожный вывод.',
    example:'The team tested two schedules. People working from home finished slightly more tasks, whereas new colleagues needed extra support. The manager suggested keeping both options. However, the trial lasted only a month. The results suggest that a longer trial would be useful.',
    check:'Восстанови полное придаточное вместо working from home. Объясни, что сравнивает whereas и зачем нужен however. Проверь, не звучит ли итог увереннее, чем позволяют данные.'
  },
  B225:{
    title:'Почему мы не уехали',
    task:'Расскажи историю сорванной поездки. Что вы собирались сделать, что вот-вот должно было случиться, что вы взяли на всякий случай и кто на самом деле всех выручил.',
    example:'We were going to leave at six. We had packed warm clothes in case it snowed. We were just about to lock the door when the phone rang. Only then did we find out that the road was closed. It was our neighbour who had called. What we needed was a new plan, and he had one.',
    check:'Was going to говорит о плане, was about to о последней минуте. После in case нет would. Only then меняет порядок слов. В It was … who выделен тот, кто помог.'
  },
  B230:{
    title:'Отзыв о гостинице',
    task:'Напиши отзыв о гостинице. Опиши комнату двумя или тремя признаками, скажи, как далеко море, что тебе предложили и сколько гостей остались довольны.',
    example:'We were given a lovely big white room with a sea view. The beach is ten minutes’ walk away. Most of the staff speak English, and none of them were rude. We were offered a three-day boat trip. Is it worth the money? I think so.',
    check:'Мнение и размер стоят раньше цвета. Проверь апостроф в minutes’ и дефис в three-day. Перед the staff нужен of. Were given говорит о том, что получили вы.'
  }
}

export function CourseProject({code}:{code:string}){
  const p=projects[code]
  return <details className="gc-project">
    <summary><MessagesSquare size={18}/>Задача блока<ChevronDown size={18}/></summary>
    <h3>{p.title}</h3>
    <p>{p.task}</p>
    <p>Сначала ответь своими словами вслух или на бумаге. Баллы за эту часть не начисляются.</p>
    <details><summary>Пример и самопроверка<ChevronDown size={18}/></summary>
      <p lang="en">{p.example}</p>
      <p>{p.check}</p>
    </details>
  </details>
}
