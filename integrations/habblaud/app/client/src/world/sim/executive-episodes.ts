import type { HeldItem, Pose } from '../../art/api';

export type EpisodeActor = 'lead' | 'director' | 'reception';
export type EpisodeScreen = 'prototype' | 'plan' | 'delivery';
export type Beat = readonly [EpisodeActor, string, Pose, HeldItem, EpisodeScreen?];
export type Episode = {
  title: string;
  location: 'reception' | 'cabinet';
  beats: readonly [Beat, Beat, Beat, Beat];
};

export const officeEpisodes: readonly Episode[] = [
  { title: 'Лунная доставка', location: 'reception', beats: [
    ['reception', 'Посылка с Луны. Адрес: третье окно слева.', 'read', 'box'],
    ['lead', 'В накладной: «Хрупкое, внутри кратер».', 'read', 'papers'],
    ['reception', 'Это мой вулкан из пластилина. Осторожно, он спит.', 'talk', 'box'],
    ['lead', 'Оставим в вестибюле. Вулканам тоже нужна витрина.', 'cheer', 'none'],
  ] },
  { title: 'Город на экране', location: 'cabinet', beats: [
    ['director', 'Выключишь лампу на секунду? Тут кое-что видно.', 'use', 'tablet'],
    ['lead', 'Это же наш офис. А где свет в окнах?', 'read', 'tablet', 'plan'],
    ['director', 'Смотри: один щелчок, и зажигается целый квартал.', 'use', 'tablet', 'prototype'],
    ['lead', 'И один человек ещё не ушёл. Надеюсь, это кот.', 'laugh', 'none'],
  ] },
  { title: 'Зонт с историей', location: 'reception', beats: [
    ['director', 'У стойки оставили зонт. На бирке просто звезда.', 'talk', 'none'],
    ['reception', 'Это пароль. Если сказать «звезда», дождь кончается.', 'read', 'book'],
    ['director', 'Проверим у окна. Звезда!', 'raise_hand', 'none'],
    ['reception', 'Хм. Моросит. Значит, пароль для мелкого дождя.', 'laugh', 'none'],
  ] },
  { title: 'Титры на весь экран', location: 'cabinet', beats: [
    ['lead', 'Для премьеры не хватает финальных титров.', 'talk', 'papers', 'prototype'],
    ['director', 'Крупнее всего напиши имя того, кто сделал макет.', 'read', 'tablet'],
    ['lead', 'Смотри. Его имя заняло весь экран.', 'use', 'tablet', 'delivery'],
    ['director', 'Отлично. Осталось объяснить коту, что это не афиша концерта.', 'laugh', 'none'],
  ] },
  { title: 'Тайный язык лифта', location: 'reception', beats: [
    ['reception', 'В лифте кто-то нажал первый этаж три раза.', 'read', 'phone'],
    ['lead', 'Это запрос на аварийную посадку?', 'talk', 'none'],
    ['reception', 'Нет, так я вызываю бабушку. Она на первом.', 'raise_hand', 'none'],
    ['lead', 'Самая быстрая связь в здании. Без пароля и обновлений.', 'laugh', 'none'],
  ] },
];

export function pickOfficeEpisode(turn: number): Episode {
  return officeEpisodes[turn % officeEpisodes.length];
}

/** Рабочая тема: вымышленные истории, не связанные с рабочими карточками. */
export const workOfficeEpisodes: readonly Episode[] = [
  { title: "Финал, точно финал", location: 'reception', beats: [
    ["reception", "Склад прислал «Остатки_финал_точно.xlsx».", "read", "papers"],
    ["lead", "А вчерашний «финал» чем не устроил?", "talk", "none"],
    ["reception", "Он теперь «финал_старый_не_удалять».", "read", "papers"],
    ["lead", "Семейный архив. Только вместо фотографий — остатки.", "laugh", "none"],
  ] },
  { title: "Поработали с нейросетью", location: 'cabinet', beats: [
    ["director", "Попросил ИИ сократить протокол.", "use", "tablet", "prototype"],
    ["lead", "И что осталось?", "talk", "none"],
    ["director", "«Встретились. Назначили ещё встречу».", "read", "tablet", "delivery"],
    ["lead", "А ведь мы два часа старались, чтоб это было не так очевидно.", "laugh", "none"],
  ] },
  { title: "Закупщик у стойки", location: 'reception', beats: [
    ["reception", "Поставщик обещает: «Всё есть, можно забирать».", "read", "phone"],
    ["director", "А адрес дал?", "talk", "none"],
    ["reception", "Нет. Говорит: «Как появится — скажу».", "talk", "phone"],
    ["director", "Пиши: товар пока в пути от слов к делу.", "laugh", "none"],
  ] },
  { title: "Дедлайн на даче", location: 'cabinet', beats: [
    ["lead", "Я на даче смородину посадил. Говорю: «Чтоб к пятнице».", "raise_hand", "none"],
    ["director", "Созрела?", "talk", "none"],
    ["lead", "Нет. Но сосед спросил, зачем я с кустом разговариваю.", "talk", "none"],
    ["lead", "Говорю: «А кто ещё на совещании молча слушает?»", "laugh", "none"],
  ] },
  { title: "Ищем аналог", location: 'cabinet', beats: [
    ["director", "В карточке два одинаковых болта. Вот же аналоги.", "use", "tablet", "prototype"],
    ["lead", "Один на складе, второй — на картинке.", "read", "tablet"],
    ["director", "На картинке даже блестит.", "talk", "none"],
    ["lead", "На производство отправим тот, который можно уронить.", "laugh", "none"],
  ] },
  { title: "Вячеслав про личную жизнь", location: 'reception', beats: [
    ["lead", "Жена говорит: «В спальне сегодня без ноутбука».", "raise_hand", "none"],
    ["reception", "Романтика?", "talk", "none"],
    ["lead", "Тоже так подумал. Даже рубашку погладил.", "talk", "none"],
    ["lead", "А она удлинитель забрала: пылесосить некуда включить.", "laugh", "none"],
  ] },
  { title: "Принтер с характером", location: 'reception', beats: [
    ["reception", "Принтер зажевал заявление на отпуск.", "read", "papers"],
    ["lead", "Первый раз вижу, чтоб технику так задело чужое счастье.", "talk", "none"],
    ["reception", "Может, его тоже в отпуск?", "talk", "none"],
    ["lead", "Ага. За свой счёт, тонер не выдавать.", "laugh", "none"],
  ] },
  { title: "Резервный план", location: 'cabinet', beats: [
    ["lead", "Сын спросил, что такое резервная копия.", "raise_hand", "none"],
    ["director", "Про файлы объяснил?", "talk", "none"],
    ["lead", "На пельменях. Одна пачка в кастрюле, другая в морозилке.", "talk", "none"],
    ["lead", "Утром в морозилке пусто. Бэкап сделал, права не настроил.", "laugh", "none"],
  ] },
  { title: "Когда именно завтра", location: 'cabinet', beats: [
    ["lead", "Доставка приедет завтра. А у нас в таблице уже сегодня.", "read", "tablet", "plan"],
    ["director", "Таблица с утра обновлялась?", "talk", "none"],
    ["lead", "Угу. Вчерашнее «завтра» обновилось до сегодняшнего.", "use", "tablet"],
    ["director", "Вот и автоматизировали перенос срока.", "laugh", "none"],
  ] },
  { title: "Вячеслав про смету", location: 'cabinet', beats: [
    ["lead", "Заказал шкаф. Сборщик говорит: «По смете две тысячи».", "raise_hand", "none"],
    ["director", "А вышло?", "talk", "none"],
    ["lead", "Шесть. Две — если пол горизонтальный.", "talk", "none"],
    ["lead", "Остальное — за знакомство с нашей квартирой.", "laugh", "none"],
  ] },
  { title: "Офисный кружок", location: 'reception', beats: [
    ["reception", "У нас новая привычка: кто допил кофе, тот варит следующий.", "talk", "coffee"],
    ["lead", "Поэтому тут все по полглотка оставляют?", "read", "coffee"],
    ["reception", "По полглотка — это раньше. Теперь по капле.", "talk", "coffee"],
    ["lead", "Не офис, а кружок оптимизации.", "laugh", "none"],
  ] },
];

export const holidayOfficeEpisodes: readonly Episode[] = [
  { title: "Гирлянда по ведомости", location: 'reception', beats: [
    ["reception", "Склад нашёл три гирлянды. По описи все рабочие.", "read", "papers"],
    ["lead", "А руками проверяли?", "talk", "none"],
    ["reception", "Две не горят. Зато у третьей три режима.", "talk", "none"],
    ["lead", "По описи сходится. Праздник состоится.", "laugh", "none"],
  ] },
  { title: "Тот самый январь", location: 'cabinet', beats: [
    ["lead", "Коллега говорит: «С понедельника начну новую жизнь».", "raise_hand", "none"],
    ["director", "И как?", "talk", "none"],
    ["lead", "Начал. Поставил будильник на полчаса раньше.", "talk", "none"],
    ["lead", "Теперь на полчаса дольше лежит и думает о новой жизни.", "laugh", "none"],
  ] },
];

/** Сезон считаем по московскому времени независимо от времени на ПК зрителя. */
export function pickWorkOfficeEpisode(turn: number, now = Date.now()): Episode {
  const month = new Date(now + 3 * 3600_000).getUTCMonth();
  const pool = month === 11 || month === 0
    ? [...workOfficeEpisodes.slice(0, 2), holidayOfficeEpisodes[0], ...workOfficeEpisodes.slice(2, 8), holidayOfficeEpisodes[1], ...workOfficeEpisodes.slice(8)]
    : workOfficeEpisodes;
  return pool[turn % pool.length];
}
