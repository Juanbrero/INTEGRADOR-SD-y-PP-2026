import { readdirSync } from 'node:fs';
import { stickerTeamKey } from './src/utils/stickerArt.js';

const assetAliases = {
    bosnia: 'bosniayherzegovina',
    korea: 'coreadelsur',
    republicacongo: 'rdcongo',
    republicademocraticadelcongo: 'rdcongo',
};

const assets = new URL('./public/assets/', import.meta.url);
const imageExtension = /\.(avif|jpe?g|jfif|png|webp)$/i;
const publicPath = (...parts) => `/assets/${parts.map(encodeURIComponent).join('/')}`;
const imageNames = directory => readdirSync(directory, { withFileTypes: true })
    .filter(entry => entry.isFile() && imageExtension.test(entry.name))
    .map(entry => entry.name)
    .sort();

export function buildStickerArtManifest() {
    const manifest = {};
    const teamSlots = name => {
        const key = stickerTeamKey(name);
        return manifest[assetAliases[key] || key] ??= {};
    };

    for (const filename of imageNames(new URL('teams/', assets))) {
        teamSlots(filename.replace(imageExtension, ''))[1] = publicPath('teams', filename);
    }

    const players = new URL('players/', assets);
    for (const entry of readdirSync(players, { withFileTypes: true })) {
        if (!entry.isDirectory()) continue;
        const slots = teamSlots(entry.name);
        const folder = new URL(`${encodeURIComponent(entry.name)}/`, players);
        for (const filename of imageNames(folder)) {
            const stem = filename.replace(imageExtension, '');
            if (/^\d+$/.test(stem)) {
                slots[Number(stem)] ??= publicPath('players', entry.name, filename);
            }
        }
    }

    return manifest;
}
