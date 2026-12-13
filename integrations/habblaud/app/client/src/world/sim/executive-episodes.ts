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
