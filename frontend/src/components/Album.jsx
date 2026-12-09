import { useEffect, useState } from 'react';
import { request, signedRequest, waitForConfirmation } from '../utils/api';
import { stickerImagesFor } from '../utils/stickerArt';
import { ArrowLeft, ArrowRight, BookOpen, Gift, Star } from 'lucide-react';
import '../styles/album.css';

const rewards = [
    ['LOGIN_DIARIO', 'Login diario', 50],
    ['COLECCIONISTA_PRINCIPIANTE', 'Cinco figuritas', 500],
    ['FIGURITA_DORADA', 'Figurita dorada', 2000],
    ['HOJA_COMPLETA', 'Selección completa', 5000],
];

const rarityOrder = { 'Común': 0, 'Épica': 1, Legendaria: 2 };
const rarityClass = { 'Épica': ' is-epic', Legendaria: ' is-legendary' };

function AlbumSticker({ player, number, image, owned, isGolden, groupPhoto = false }) {
    const Tag = groupPhoto ? 'figure' : 'li';
    const Caption = groupPhoto ? 'figcaption' : 'div';

    return (
        <Tag className={`album-sticker${owned ? ' is-owned' : ''}${rarityClass[owned?.rareza] ?? ''}${groupPhoto ? ' album-sticker--group' : ''}`}
            title={player}>
            <div className="album-sticker-media">
                {image && (
                    <img className="album-sticker-art" src={image} alt="" loading="lazy" decoding="async"
                        onError={event => { event.currentTarget.hidden = true; }} />
                )}
                <span className="album-sticker-number">#{number}</span>
            </div>
            <Caption className="album-sticker-footer">
                <span className="album-sticker-label">{player}</span>
                <span className="album-sticker-state">
                    {isGolden && <Star size={11} aria-hidden="true" />}
                    {owned ? owned.rareza : 'Falta'}
                </span>
            </Caption>
        </Tag>
    );
}

export default function Album({ figuritas, privateKey, publicKeyPem, onRewardClaimed, onBack, initialTeam }) {
    const [claiming, setClaiming] = useState(false);
    const [claimMessage, setClaimMessage] = useState('');
    const [template, setTemplate] = useState(null);
    const [loadError, setLoadError] = useState('');
    const [page, setPage] = useState({ index: null, direction: '' });

    useEffect(() => {
        window.scrollTo({ top: 0, behavior: 'instant' });
        const controller = new AbortController();
        request('/album_template', { signal: controller.signal })
            .then(setTemplate)
            .catch(error => {
                if (!controller.signal.aborted) setLoadError(error.message);
            });
        return () => controller.abort();
    }, []);

    const teams = Object.keys(template?.equipos ?? {}).sort((a, b) => a.localeCompare(b, 'es'));
    const pageIndex = page.index ?? Math.max(0, teams.indexOf(initialTeam));
    const team = teams[pageIndex];
    const players = template?.equipos[team] ?? [];
    const images = team ? stickerImagesFor(team) : {};
    const owned = new Map();
    for (const sticker of figuritas) {
        if (sticker.equipo !== team) continue;
        const current = owned.get(sticker.jugador);
        if (!current || (rarityOrder[sticker.rareza] ?? 0) > (rarityOrder[current.rareza] ?? 0)) {
            owned.set(sticker.jugador, sticker);
        }
    }
    const ownedCount = players.filter(player => owned.has(player)).length;
    const groupIndex = players.findIndex(player => player.startsWith('Foto Grupal de '));

    const renderSticker = (player, index) => {
        const sticker = owned.get(player);
        return (
            <AlbumSticker key={index} player={player} number={index + 1} image={images[index + 1]} owned={sticker}
                isGolden={sticker?.rareza === 'Legendaria' && template.jugadores_dorados.includes(player)}
                groupPhoto={index === groupIndex} />
        );
    };

    const goToPage = (index) => {
        if (index < 0 || index >= teams.length || index === pageIndex) return;
        setPage({ index, direction: index > pageIndex ? 'next' : 'previous' });
        window.scrollTo({ top: 0, behavior: 'instant' });
    };

    const handlePageKeys = event => {
        if (event.target.tagName === 'SELECT' || event.altKey || event.ctrlKey || event.metaKey) return;
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
            event.preventDefault();
            goToPage(pageIndex + (event.key === 'ArrowRight' ? 1 : -1));
        }
    };

    const claimReward = async (desafio_id) => {
        setClaiming(true);
        setClaimMessage('Firmando transacción de recompensa...');
        try {
            const receipt = await signedRequest('/smart_contracts/claim_reward', privateKey, publicKeyPem, {
                tipo_desafio: desafio_id,
            });
            setClaimMessage('Recompensa enviada a minar.');
            const confirmed = await waitForConfirmation(receipt.operation_id);
            setClaimMessage(confirmed ? '¡Recompensa confirmada!' : 'La recompensa sigue pendiente.');
            if (confirmed) onRewardClaimed?.();

            setTimeout(() => setClaimMessage(''), 3000);
        } catch (error) {
            setClaimMessage(error.message);
            setTimeout(() => setClaimMessage(''), 5000);
        }
        setClaiming(false);
    };

    return (
        <section className="album" aria-labelledby="album-title" onKeyDown={handlePageKeys}>
            <header className="album-header">
                <button type="button" className="glass-button album-control" aria-label="Volver al inicio" onClick={onBack}>
                    <ArrowLeft size={17} aria-hidden="true" /> <span>Volver</span>
                </button>
                <h1 id="album-title"><BookOpen size={22} aria-hidden="true" /> Mi Álbum Digital</h1>
                <details className="album-achievements">
                    <summary className="glass-button album-control">
                        <Gift size={17} aria-hidden="true" /> Logros
                    </summary>
                    <div className="album-rewards glass-panel">
                        {rewards.map(([id, label, points]) => (
                            <button key={id} type="button" className="glass-button" onClick={() => claimReward(id)} disabled={claiming}>
                                <span>{label}</span><span>{points} PTS</span>
                            </button>
                        ))}
                    </div>
                </details>
            </header>
            {claimMessage && <p className="album-message" role="status">{claimMessage}</p>}

            {team ? (
                <>
                    <nav className="album-pager" aria-label="Páginas del álbum">
                        <button type="button" className="glass-button album-control" aria-label="Página anterior"
                            disabled={pageIndex === 0} onClick={() => goToPage(pageIndex - 1)}>
                            <ArrowLeft size={18} aria-hidden="true" /> <span>Anterior</span>
                        </button>
                        <div className="album-page-picker">
                            <span aria-live="polite">Página {pageIndex + 1} de {teams.length}</span>
                            <select className="glass-input" aria-label="Ir a una selección"
                                value={pageIndex} onChange={event => goToPage(Number(event.target.value))}>
                                {teams.map((name, index) => <option key={name} value={index}>{name}</option>)}
                            </select>
                        </div>
                        <button type="button" className="glass-button album-control" aria-label="Página siguiente"
                            disabled={pageIndex === teams.length - 1} onClick={() => goToPage(pageIndex + 1)}>
                            <span>Siguiente</span> <ArrowRight size={18} aria-hidden="true" />
                        </button>
                    </nav>

                    <div className="album-book">
                        <article key={team} className={`album-page album-page--${page.direction || 'initial'}`} aria-labelledby="album-team">
                            <header className={`album-page-heading${groupIndex >= 0 ? ' album-page-heading--with-photo' : ''}`}>
                                <div className="album-page-identity">
                                    <h2 id="album-team">{team}</h2>
                                    <span className="album-progress" aria-label={`${ownedCount} de ${players.length} figuritas coleccionadas`}>
                                        {ownedCount} / {players.length}
                                    </span>
                                </div>
                                {groupIndex >= 0 && renderSticker(players[groupIndex], groupIndex)}
                            </header>
                            <ol className="album-stickers" tabIndex={0} aria-label={`Figuritas de ${team}`}>
                                {players.map((player, index) => index === groupIndex ? null : renderSticker(player, index))}
                            </ol>
                        </article>
                    </div>
                </>
            ) : (
                <p className="album-message" role={loadError ? 'alert' : 'status'}>
                    {loadError || (template ? 'El álbum todavía no tiene selecciones.' : 'Cargando álbum…')}
                </p>
            )}
        </section>
    );
}
