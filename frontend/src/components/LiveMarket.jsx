import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Store } from 'lucide-react';
import { request, signedRequest } from '../utils/api';
import { stickerImageFor, stickerTeamKey } from '../utils/stickerArt';
import { TradeBoard, TradeHistory, TradePager, TradeSelection } from './TradePanels';
import '../styles/live-market.css';

const views = [
    ['browse', 'Explorar'],
    ['mine', 'Mis publicaciones'],
    ['offers', 'Propuestas'],
];

function ListingCard({ listing, catalogue, children }) {
    const card = listing.figurita;
    const image = stickerImageFor(card, catalogue);
    const groupPhoto = card.jugador.startsWith('Foto Grupal de ');
    return (
        <article className="glass-panel live-listing">
            <div className={`live-listing-image${groupPhoto ? ' live-listing-image--group' : ''}`}>
                {image && <img src={image} alt="" loading="lazy" />}
            </div>
            <div className="live-listing-info">
                <h3>{card.jugador}</h3>
                <p>{card.equipo} · {card.rareza}</p>
                <p>Publicada por {listing.titular_alias}</p>
                {children}
            </div>
        </article>
    );
}

export default function LiveMarket({ address, privateKey, publicKeyPem, onBack, onOpenAlbum }) {
    const [view, setView] = useState('browse');
    const [query, setQuery] = useState('');
    const [browsePage, setBrowsePage] = useState(0);
    const [listings, setListings] = useState(null);
    const [cards, setCards] = useState(null);
    const [offers, setOffers] = useState([]);
    const [catalogue, setCatalogue] = useState({});
    const [publicationCard, setPublicationCard] = useState('');
    const [targetId, setTargetId] = useState('');
    const [selected, setSelected] = useState(() => new Set());
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState('');
    const [error, setError] = useState('');
    const [refreshError, setRefreshError] = useState('');
    const requestId = useRef(null);
    const loadVersion = useRef(0);

    const sign = useCallback((path, payload) => signedRequest(path, privateKey, publicKeyPem, payload),
        [privateKey, publicKeyPem]);

    const load = useCallback(async signal => {
        const version = ++loadVersion.current;
        const [market, inventory, history] = await Promise.all([
            request('/live_market/listings', { signal }),
            request(`/wallet/tradable?address=${encodeURIComponent(address)}`, { signal }),
            sign('/smart_contracts/list_swap_offers', { action: 'list_swap_offers' }),
        ]);
        if (signal?.aborted || version !== loadVersion.current) return;
        setListings(market.publicaciones);
        setCards(inventory.figuritas);
        setOffers(history.ofertas.filter(offer => offer.listing_id));
        setRefreshError('');
    }, [address, sign]);

    useEffect(() => {
        window.scrollTo({ top: 0, behavior: 'instant' });
        const controller = new AbortController();
        request('/album_template', { signal: controller.signal })
            .then(data => setCatalogue(data.equipos))
            .catch(() => {});
        return () => controller.abort();
    }, []);

    useEffect(() => {
        if (!address) return;
        const controller = new AbortController();
        let timer;
        const poll = async () => {
            try {
                await load(controller.signal);
            } catch (err) {
                if (!controller.signal.aborted) setRefreshError(err.message);
            } finally {
                if (!controller.signal.aborted) timer = setTimeout(poll, 3000);
            }
        };
        timer = setTimeout(poll, 0);
        return () => {
            controller.abort();
            clearTimeout(timer);
        };
    }, [address, load]);

    const target = listings?.find(listing => listing.listing_id === targetId);
    const ownListings = (listings ?? []).filter(listing => listing.titular_wallet === address);
    const searchWords = query.trim().split(/\s+/).map(stickerTeamKey).filter(Boolean);
    const matches = (listings ?? []).filter(({ titular_wallet, titular_alias, figurita }) => {
        if (titular_wallet === address) return false;
        const searchText = stickerTeamKey(`${figurita.jugador} ${figurita.equipo} ${figurita.rareza} ${titular_alias}`);
        return searchWords.every(word => searchText.includes(word));
    });
    const pageSize = 9;
    const pages = Math.ceil(matches.length / pageSize);
    const page = Math.min(browsePage, Math.max(0, pages - 1));
    const offeredCards = (cards ?? []).filter(card => selected.has(card.fig_id));
    const unavailable = offeredCards.length !== selected.size;
    const readyToPublish = cards?.some(card => card.fig_id === publicationCard);
    const disabled = busy || !address;

    const run = async action => {
        setBusy(true);
        setMessage('');
        setError('');
        try {
            await action();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const send = async (path, payload) => {
        const intent = JSON.stringify(payload);
        if (requestId.current?.intent !== intent) requestId.current = { intent, id: crypto.randomUUID() };
        await sign(path, { ...payload, request_id: requestId.current.id });
        requestId.current = null;
    };

    const publish = () => run(async () => {
        await send('/live_market/publish', { action: 'publish_listing', fig_id: publicationCard });
        setPublicationCard('');
        setMessage('Figurita publicada en Live Market.');
        await load();
    });

    const withdraw = id => run(async () => {
        await sign('/live_market/withdraw', { action: 'withdraw_listing', listing_id: id });
        setMessage('Publicación retirada.');
        await load();
    });

    const propose = () => run(async () => {
        await send('/smart_contracts/create_swap_offer', {
            action: 'create_swap_offer', listing_id: targetId, fig_x: offeredCards.map(card => card.fig_id).sort(),
        });
        setTargetId('');
        setSelected(new Set());
        setView('offers');
        setMessage('Propuesta enviada. El titular puede aceptarla o rechazarla.');
        await load();
    });

    const respond = (offer_id, action) => run(async () => {
        await sign('/smart_contracts/respond_swap_offer', { action, offer_id });
        await load();
    });

    const toggleOffer = id => setSelected(previous => {
        const next = new Set(previous);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        return next;
    });

    return (
        <section className="swap-market live-market" aria-labelledby="live-market-title">
            <header className="swap-header">
                <button className="glass-button swap-button swap-button--secondary" type="button" onClick={onBack}>
                    <ArrowLeft size={17} aria-hidden="true" /> Volver
                </button>
                <h1 id="live-market-title"><Store size={25} aria-hidden="true" /> Live Market</h1>
            </header>

            <div className="live-tabs" role="group" aria-label="Vistas de Live Market">
                {views.map(([id, label]) => (
                    <button key={id} type="button" className="swap-view-button" aria-pressed={view === id} disabled={busy}
                        onClick={() => { setView(id); setMessage(''); setError(''); }}>{label}</button>
                ))}
            </div>

            {message && <p className="swap-notice" role="status">{message}</p>}
            {(error || refreshError) && <p className="swap-error" role="alert">{error || refreshError}</p>}

            {view === 'browse' && !targetId && (
                <section className="live-content" aria-label="Publicaciones activas">
                    <div className="glass-panel live-search">
                        <label htmlFor="live-search">Buscar figuritas publicadas</label>
                        <input id="live-search" type="search" className="glass-input" placeholder="Nombre, selección o alias"
                            value={query} onChange={event => { setQuery(event.target.value); setBrowsePage(0); }} />
                    </div>
                    <TradePager page={page} pages={pages} label="Páginas de publicaciones" onChange={setBrowsePage} />
                    <div className="live-listings">
                        {matches.slice(page * pageSize, (page + 1) * pageSize).map(listing => (
                            <ListingCard key={listing.listing_id} listing={listing} catalogue={catalogue}>
                                <button type="button" className="glass-button swap-button" disabled={disabled}
                                    onClick={() => { setTargetId(listing.listing_id); setSelected(new Set()); }}>
                                    Proponer intercambio
                                </button>
                            </ListingCard>
                        ))}
                    </div>
                    {!matches.length && <p className="swap-empty">{listings ? 'No hay publicaciones para esta búsqueda.' : 'Cargando publicaciones…'}</p>}
                </section>
            )}

            {view === 'browse' && targetId && (
                <section className="live-content" aria-label="Preparar propuesta">
                    <button type="button" className="glass-button swap-button swap-button--secondary live-back"
                        onClick={() => setTargetId('')} disabled={busy}>Volver a publicaciones</button>
                    {target ? (
                        <>
                            <div className="live-proposal">
                                <ListingCard listing={target} catalogue={catalogue} />
                                <TradeBoard title="Tus repetidas disponibles" action="Ofrecer" cards={cards} catalogue={catalogue}
                                    view="grid" emptyText="No tenés repetidas disponibles para esta propuesta."
                                    selected={selected} onSelect={toggleOffer} disabled={disabled} />
                            </div>
                            <div className="glass-panel swap-checkout">
                                <TradeSelection title="Ofrecés" cards={offeredCards} emptyText="Elegí los ejemplares que ofrecés" />
                                <button type="button" className="glass-button swap-button" onClick={propose}
                                    disabled={disabled || !offeredCards.length || unavailable}>Enviar propuesta</button>
                                {unavailable && (
                                    <button type="button" className="glass-button swap-button swap-button--secondary" disabled={busy}
                                        onClick={() => setSelected(new Set(offeredCards.map(card => card.fig_id)))}>
                                        Quitar ejemplares que ya no están disponibles
                                    </button>
                                )}
                            </div>
                        </>
                    ) : <p className="swap-empty">Esta publicación ya no está disponible.</p>}
                </section>
            )}

            {view === 'mine' && (
                <section className="live-content" aria-label="Administrar publicaciones">
                    <TradeBoard title="Elegí una repetida para publicar" action="Publicar" cards={cards} catalogue={catalogue}
                        view="grid" emptyText="No tenés repetidas disponibles para publicar."
                        selected={new Set([publicationCard])} onSelect={id => setPublicationCard(previous => previous === id ? '' : id)}
                        disabled={disabled} />
                    <button type="button" className="glass-button swap-button live-back" onClick={publish}
                        disabled={disabled || !readyToPublish}>Publicar figurita</button>
                    <h2>Tus publicaciones activas</h2>
                    {!ownListings.length && <p className="swap-empty">Todavía no hay publicaciones activas.</p>}
                    <div className="live-listings">
                        {ownListings.map(listing => (
                            <ListingCard key={listing.listing_id} listing={listing} catalogue={catalogue}>
                                <button type="button" className="glass-button swap-button swap-button--secondary" disabled={disabled}
                                    onClick={() => withdraw(listing.listing_id)}>Retirar publicación</button>
                            </ListingCard>
                        ))}
                    </div>
                </section>
            )}

            {view === 'offers' && (
                <TradeHistory offers={offers} address={address} disabled={disabled}
                    onRefresh={() => run(() => load())} onRespond={respond} onOpenAlbum={onOpenAlbum} />
            )}
        </section>
    );
}
