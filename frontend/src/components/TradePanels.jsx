import { useState } from 'react';
import { ArrowRightLeft, BookOpen, Check, RefreshCcw } from 'lucide-react';
import { stickerImageFor } from '../utils/stickerArt';
import '../styles/swap.css';

const states = {
    PENDIENTE: 'Pendiente',
    EN_MINADO: 'En minado',
    CONFIRMADA: 'Confirmada',
    RECHAZADA: 'Rechazada',
    CANCELADA: 'Cancelada',
    VENCIDA: 'Vencida',
};

const cancellationReasons = {
    PUBLICACION_ADJUDICADA: 'El titular aceptó otra propuesta para esta figurita.',
    PUBLICACION_RETIRADA: 'El titular retiró la publicación.',
};

export function TradePager({ page, pages, label, onChange }) {
    if (pages < 2) return null;
    return (
        <nav className="swap-pager" aria-label={label}>
            <button type="button" className="glass-button swap-button swap-button--secondary"
                disabled={page === 0} onClick={() => onChange(page - 1)}>Anterior</button>
            <span aria-live="polite">Página {page + 1} de {pages}</span>
            <button type="button" className="glass-button swap-button swap-button--secondary"
                disabled={page === pages - 1} onClick={() => onChange(page + 1)}>Siguiente</button>
        </nav>
    );
}

export function TradeBoard({ title, action, cards, catalogue, view, emptyText, selected, onSelect, disabled }) {
    return (
        <section className="glass-panel swap-board" aria-label={title}>
            <header className="swap-board-heading">
                <h2>{title}</h2>
                {cards && <span>{cards.length} {cards.length === 1 ? 'disponible' : 'disponibles'}</span>}
            </header>
            {cards?.length ? (
                <ul className={`swap-cards swap-cards--${view}`}>
                    {cards.map((card, index) => {
                        const image = stickerImageFor(card, catalogue);
                        const isGroup = card.jugador.startsWith('Foto Grupal de ');
                        const checked = selected.has(card.fig_id);
                        return (
                            <li key={card.fig_id}>
                                <button className="swap-card" type="button" disabled={disabled}
                                    aria-label={`${action} ${card.jugador}, ${card.rareza}, ejemplar ${index + 1}`}
                                    aria-pressed={checked} onClick={() => onSelect(card.fig_id)}>
                                    <span className={`swap-card-art${isGroup ? ' swap-card-art--group' : ''}`}>
                                        {image ? <img src={image} alt="" loading="lazy" /> : null}
                                        {checked && <span className="swap-card-check" aria-hidden="true"><Check size={15} /></span>}
                                    </span>
                                    <span className="swap-card-caption">
                                        <strong>{card.jugador}</strong>
                                        <small>{card.equipo} · {card.rareza}</small>
                                    </span>
                                </button>
                            </li>
                        );
                    })}
                </ul>
            ) : (
                <p className="swap-empty">{emptyText}</p>
            )}
        </section>
    );
}

export function TradeSelection({ title, cards, emptyText }) {
    return (
        <div className="swap-card-summary">
            <span>{title}{cards.length > 0 && ` · ${cards.length}`}</span>
            {cards.length ? (
                <ul>
                    {cards.map(card => (
                        <li key={card.fig_id}>
                            <strong>{card.jugador}</strong>
                            <small>{card.equipo} · {card.rareza}</small>
                        </li>
                    ))}
                </ul>
            ) : <strong>{emptyText}</strong>}
        </div>
    );
}

export function TradeHistory({ offers, address, disabled, onRefresh, onRespond, onOpenAlbum }) {
    const [requestedPage, setPage] = useState(0);
    const pageSize = 3;
    const pages = Math.ceil(offers.length / pageSize);
    const page = Math.min(requestedPage, Math.max(0, pages - 1));
    return (
        <section className="swap-history" aria-labelledby="swap-history-title">
            <header className="swap-history-heading">
                <h2 id="swap-history-title">Ofertas enviadas y recibidas</h2>
                <button className="glass-button swap-button" type="button" onClick={onRefresh} disabled={disabled}>
                    <RefreshCcw size={15} aria-hidden="true" /> Actualizar
                </button>
            </header>
            <TradePager page={page} pages={pages} label="Páginas del historial de ofertas" onChange={setPage} />
            {!offers.length && <p className="swap-empty">Todavía no hay ofertas.</p>}
            {offers.slice(page * pageSize, (page + 1) * pageSize).map(offer => {
                const incoming = offer.receptor_wallet === address;
                const received = incoming ? offer.figuritas_ofrecidas : offer.figuritas_solicitadas;
                const sent = incoming ? offer.figuritas_solicitadas : offer.figuritas_ofrecidas;
                const confirmed = offer.estado === 'CONFIRMADA';
                const teams = [...new Set(received.map(card => card.equipo))];
                return (
                    <article key={offer.offer_id} className="glass-panel swap-offer">
                        <div className="swap-offer-heading">
                            <div>
                                <h3>{incoming ? `Recibida de ${offer.emisor_alias}` : `Enviada a ${offer.receptor_alias}`}</h3>
                                {offer.listing_id && <small>Live Market</small>}
                            </div>
                            <span className={`swap-offer-status swap-offer-status--${offer.estado.toLowerCase()}`}>
                                {states[offer.estado]}{offer.block_index != null && ` · Bloque ${offer.block_index}`}
                            </span>
                        </div>
                        {offer.motivo_cancelacion && <p className="swap-empty">{cancellationReasons[offer.motivo_cancelacion]}</p>}
                        <div className="swap-offer-pair">
                            <TradeSelection title={confirmed ? 'Entregaste' : 'Entregás'} cards={sent} />
                            <ArrowRightLeft size={20} aria-hidden="true" />
                            <TradeSelection title={confirmed ? 'Recibiste' : 'Recibís'} cards={received} />
                        </div>
                        {offer.estado === 'PENDIENTE' && (
                            <div className="swap-offer-actions">
                                {incoming ? <>
                                    <button className="glass-button swap-button" type="button" disabled={disabled}
                                        onClick={() => onRespond(offer.offer_id, 'accept')}>Aceptar</button>
                                    <button className="glass-button swap-button swap-button--secondary" type="button" disabled={disabled}
                                        onClick={() => onRespond(offer.offer_id, 'reject')}>Rechazar</button>
                                </> : (
                                    <button className="glass-button swap-button swap-button--secondary" type="button" disabled={disabled}
                                        onClick={() => onRespond(offer.offer_id, 'cancel')}>Cancelar</button>
                                )}
                            </div>
                        )}
                        {confirmed && (
                            <div className="swap-offer-actions">
                                {teams.map(team => (
                                    <button key={team} className="glass-button swap-button swap-button--secondary" type="button"
                                        onClick={() => onOpenAlbum(team)}>
                                        <BookOpen size={16} aria-hidden="true" />
                                        {teams.length === 1 ? 'Ver en mi álbum' : `Ver ${team} en mi álbum`}
                                    </button>
                                ))}
                            </div>
                        )}
                    </article>
                );
            })}
        </section>
    );
}

