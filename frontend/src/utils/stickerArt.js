/* global __STICKER_ART__ */

export function stickerTeamKey(name) {
    return name.normalize('NFD').toLowerCase().replace(/[^a-z0-9]/g, '');
}

export function stickerImagesFor(team) {
    return __STICKER_ART__[stickerTeamKey(team)] ?? {};
}

export function stickerImageFor({ equipo, jugador }, catalogue) {
    const index = catalogue[equipo]?.indexOf(jugador) ?? -1;
    return index >= 0 ? stickerImagesFor(equipo)[index + 1] : undefined;
}
