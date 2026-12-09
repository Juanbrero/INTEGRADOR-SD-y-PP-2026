import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRightLeft, Grid2X2, List, Search } from 'lucide-react';
import { request, signedRequest } from '../utils/api';
import { TradeBoard, TradeHistory, TradeSelection } from './TradePanels';

const getTradable = (address, signal) =>
    request(`/wallet/tradable?address=${encodeURIComponent(address)}`, { signal }).then(data => data.figuritas);

function toggleSticker(selected, id) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
}

export default function SwapP2P({ address, privateKey, publicKeyPem, onBack, onOpenAlbum }) {
    const [alias, setAlias] = useState('');
    const [contact, setContact] = useState(null);
    const [ownCards, setOwnCards] = useState(null);
    const [partnerCards, setPartnerCards] = useState(null);
    const [offered, setOffered] = useState(() => new Set());
    const [wanted, setWanted] = useState(() => new Set());
    const [offers, setOffers] = useState([]);
    const [catalogue, setCatalogue] = useState({});
    const [view, setView] = useState('grid');
    const [message, setMessage] = useState('');
    const [error, setError] = useState('');
    const [refreshError, setRefreshError] = useState('');
    const [busy, setBusy] = useState(false);
    const previousRequest = useRef(null);
    const loadVersion = useRef(0);
    const peerAddress = contact?.address;

    useEffect(() => {
        window.scrollTo({ top: 0, behavior: 'instant' });
        const controller = new AbortController();
        request('/album_template', { signal: controller.signal })
            .then(data => setCatalogue(data.equipos))
            .catch(() => {}); // Las figuritas también se pueden seleccionar por nombre.
        return () => controller.abort();
    }, []);

    const load = useCallback(async (signal) => {
        const sequence = ++loadVersion.current;
        const [inbox, own, peer] = await Promise.all([
            signedRequest('/smart_contracts/list_swap_offers', privateKey, publicKeyPem, { action: 'list_swap_offers' }),
            getTradable(address, signal),
            peerAddress ? getTradable(peerAddress, signal) : null,
        ]);
        if (signal?.aborted || sequence !== loadVersion.current) return;
        setOffers(inbox.ofertas);
        setOwnCards(own);
        if (peer) setPartnerCards({ address: peerAddress, cards: peer });
        setRefreshError('');
    }, [address, privateKey, publicKeyPem, peerAddress]);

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

    const theirCards = partnerCards?.address === peerAddress ? partnerCards?.cards : null;
    const offeredCards = (ownCards ?? []).filter(card => offered.has(card.fig_id));
    const wantedCards = (theirCards ?? []).filter(card => wanted.has(card.fig_id));
    const selectionChanged = offered.size !== offeredCards.length || wanted.size !== wantedCards.length;
    const canSend = Boolean(contact && offeredCards.length && wantedCards.length && !selectionChanged);

    const run = async action => {
        setBusy(true);
        setError('');
        setMessage('');
        try {
            await action();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const lookup = event => {
        event.preventDefault();
        run(async () => {
            const query = alias.trim();
            const { wallet_id } = await request(`/wallet/resolve_alias?alias=${encodeURIComponent(query)}`);
            if (wallet_id === address) throw new Error('Elegí otra billetera para el intercambio.');
            const cards = await getTradable(wallet_id);
            setContact({ alias: query, address: wallet_id });
            setPartnerCards({ address: wallet_id, cards });
        });
    };

    const submit = () => run(async () => {
        if (!canSend) return;
        const offeredIds = offeredCards.map(card => card.fig_id).sort();
        const wantedIds = wantedCards.map(card => card.fig_id).sort();
        const selection = JSON.stringify([contact.address, offeredIds, wantedIds]);
        if (previousRequest.current?.selection !== selection) {
            previousRequest.current = { selection, id: crypto.randomUUID() };
        }
        await signedRequest('/smart_contracts/create_swap_offer', privateKey, publicKeyPem, {
            action: 'create_swap_offer', usuario_b: contact.alias,
            fig_x: offeredIds, fig_y: wantedIds, request_id: previousRequest.current.id,
        });
        previousRequest.current = null;
        setMessage(`Oferta enviada a ${contact.alias}. Está pendiente de su respuesta.`);
        setOffered(new Set());
        setWanted(new Set());
        await load();
    });

    const respond = (offerId, action) => run(async () => {
        const offer = await signedRequest('/smart_contracts/respond_swap_offer', privateKey, publicKeyPem, {
            action, offer_id: offerId,
        });
        setOffers(previous => previous.map(item => item.offer_id === offerId ? offer : item));
        await load();
    });

    const peerTitle = contact ? `Repetidas de ${contact.alias}` : 'Repetidas de la otra billetera';
    const peerEmptyText = contact
        ? 'Esta billetera no tiene repetidas disponibles.'
        : 'Buscá una billetera por alias para ver qué figuritas puede ofrecer.';

    return (
        <section className="swap-market" aria-labelledby="swap-title">
            <header className="swap-header">
                <button type="button" className="glass-button swap-button swap-button--secondary" onClick={onBack}>
                    <ArrowLeft size={17} aria-hidden="true" /> Volver
                </button>
                <h1 id="swap-title"><ArrowRightLeft size={25} aria-hidden="true" /> Mercado P2P</h1>
            </header>

            <div className="glass-panel swap-toolbar">
                <form onSubmit={lookup} className="swap-search">
                    <label htmlFor="swap-alias">Alias de la otra billetera</label>
                    <div className="swap-search-controls">
                        <input id="swap-alias" className="glass-input" value={alias} disabled={busy}
                            onChange={event => {
                                setAlias(event.target.value);
                                setContact(null);
                                setPartnerCards(null);
                                setWanted(new Set());
                            }} />
                        <button type="submit" className="glass-button swap-button" disabled={busy || !address || !alias.trim()}>
                            <Search size={16} aria-hidden="true" /> Ver sus repetidas
                        </button>
                    </div>
                </form>
                <div className="swap-view" role="group" aria-label="Vista de figuritas">
                    <button type="button" className="swap-view-button" aria-pressed={view === 'grid'} onClick={() => setView('grid')}>
                        <Grid2X2 size={17} aria-hidden="true" /> Cuadrícula
                    </button>
                    <button type="button" className="swap-view-button" aria-pressed={view === 'list'} onClick={() => setView('list')}>
                        <List size={17} aria-hidden="true" /> Lista
                    </button>
                </div>
            </div>

            <div className="swap-boards">
                <TradeBoard title="Tus repetidas" action="Ofrecer" cards={ownCards} catalogue={catalogue} view={view}
                    emptyText={ownCards ? 'No tenés repetidas disponibles. Tus ejemplares únicos siguen en Mi Álbum.' : 'Cargando tus repetidas…'}
                    selected={offered} onSelect={id => setOffered(previous => toggleSticker(previous, id))} disabled={busy} />
                <TradeBoard title={peerTitle} action="Pedir" cards={theirCards} catalogue={catalogue} view={view}
                    emptyText={peerEmptyText} selected={wanted} onSelect={id => setWanted(previous => toggleSticker(previous, id))} disabled={busy} />
            </div>

            <div className="glass-panel swap-checkout">
                <div className="swap-selection" aria-live="polite">
                    <TradeSelection title="Ofrecés" cards={offeredCards} emptyText="Elegí tus repetidas" />
                    <ArrowRightLeft size={20} aria-hidden="true" />
                    <TradeSelection title="Pedís" cards={wantedCards} emptyText="Elegí repetidas del otro lado" />
                </div>
                <button type="button" className="glass-button swap-button" onClick={submit}
                    disabled={busy || !canSend}>Enviar oferta</button>
                {selectionChanged && (
                    <div className="swap-selection-warning">
                        <p role="status">Algunos ejemplares seleccionados ya no están disponibles.</p>
                        <button className="glass-button swap-button swap-button--secondary" type="button" disabled={busy}
                            onClick={() => {
                                setOffered(new Set(offeredCards.map(card => card.fig_id)));
                                setWanted(new Set(wantedCards.map(card => card.fig_id)));
                            }}>Quitar los no disponibles</button>
                    </div>
                )}
            </div>
            {message && <p className="swap-notice" role="status">{message}</p>}
            {(error || refreshError) && <p className="swap-error" role="alert">{error || refreshError}</p>}

            <TradeHistory offers={offers} address={address} disabled={busy || !address}
                onRefresh={() => run(() => load())} onRespond={respond} onOpenAlbum={onOpenAlbum} />
        </section>
    );
}
