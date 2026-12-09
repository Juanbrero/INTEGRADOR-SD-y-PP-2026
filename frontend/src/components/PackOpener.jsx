import { useEffect, useState } from 'react';
import { request, signedRequest, waitForConfirmation } from '../utils/api';
import { stickerImageFor } from '../utils/stickerArt';
import '../styles/pack.css';

const rarityIcons = { Legendaria: '🌟', Épica: '✨' };
const PACK_PRICE = 500;
const STICKERS_PER_PACK = 5;
const pointsFormat = new Intl.NumberFormat('es-AR');

function PackSticker({ card, image }) {
  const [failedImage, setFailedImage] = useState(null);

  return (
    <li className={`card-item rarity-${card.rareza.toLowerCase()}`}>
      <div className="pack-card-media">
        {image && image !== failedImage ? (
          <img src={image} alt="" decoding="async" onError={() => setFailedImage(image)} />
        ) : (
          <span className="pack-card-placeholder" aria-hidden="true">{rarityIcons[card.rareza] ?? '⚽'}</span>
        )}
      </div>
      <div className="pack-card-caption">
        <div className="card-name">{card.jugador}</div>
        <div className="card-team">{card.equipo}</div>
        <span className="card-rarity">{card.rareza}</span>
      </div>
    </li>
  );
}

const PackOpener = ({ privateKey, publicKeyPem, onPackOpened, currentPts }) => {
  const [isOpening, setIsOpening] = useState(false);
  const [quantityInput, setQuantityInput] = useState('1');
  const [order, setOrder] = useState(null);
  const [packIndex, setPackIndex] = useState(0);
  const [catalogue, setCatalogue] = useState({});
  const [error, setError] = useState(null);
  const [message, setMessage] = useState('');

  const maxPacks = Math.max(0, Math.floor(currentPts / PACK_PRICE));
  const quantity = order?.quantity ?? Number(quantityInput);
  const affordable = Number.isSafeInteger(quantity) && quantity >= 1 && quantity <= maxPacks;
  const confirmed = Boolean(order?.confirmed);
  const canOpen = !isOpening && !confirmed && (Boolean(order) || affordable);
  const packCount = confirmed ? Math.ceil(order.receipt.cartas.length / STICKERS_PER_PACK) : 0;
  const firstCard = packIndex * STICKERS_PER_PACK;
  const selectedCards = confirmed ? order.receipt.cartas.slice(firstCard, firstCard + STICKERS_PER_PACK) : [];
  const packsLabel = quantity === 1 ? '1 sobre' : `${quantity} sobres`;
  const purchaseLabel = affordable ? `Abrir ${packsLabel} (${pointsFormat.format(quantity * PACK_PRICE)} PTS)` : 'Abrir sobres';
  const actionLabel = order?.receipt ? 'Verificar confirmación' : order ? 'Reintentar compra' : purchaseLabel;

  useEffect(() => {
    const controller = new AbortController();
    request('/album_template', { signal: controller.signal })
      .then(({ equipos }) => setCatalogue(equipos))
      .catch(() => {}); // El sobre también se puede abrir si las imágenes no están disponibles.
    return () => controller.abort();
  }, []);

  const handleBuyPack = async () => {
    if (!canOpen) return;
    setIsOpening(true);
    setError(null);
    setMessage('');
    let purchase = order ?? { id: crypto.randomUUID(), quantity };
    setOrder(purchase);
    try {
      if (!purchase.receipt) {
        const receipt = await signedRequest('/smart_contracts/buy_pack', privateKey, publicKeyPem, {
          action: 'buy_pack', request_id: purchase.id, cantidad: purchase.quantity,
        });
        purchase = { ...purchase, receipt };
        setOrder(purchase);
      }
      setMessage('Compra enviada. Esperando el bloque.');
      if (await waitForConfirmation(purchase.receipt.operation_id)) {
        setOrder({ ...purchase, confirmed: true });
        setMessage('');
        onPackOpened?.();
      } else {
        setMessage('La compra sigue pendiente. Podés volver a verificar la confirmación.');
      }
    } catch (err) {
      if (!purchase.receipt && [400, 403, 409, 422].includes(err.status)) setOrder(null);
      setMessage('');
      setError(err.message);
    } finally {
      setIsOpening(false);
    }
  };

  return (
    <div className="pack-store-container">
      <h2 className="pack-title">Gacha Store 2026</h2>
      <p className="pack-subtitle">Cada sobre cuesta 500 PTS y contiene 5 figuritas.</p>

      {confirmed ? (
        <>
          {packCount > 1 && (
            <nav className="pack-pager" aria-label="Sobres de la compra">
              <button className="glass-button" type="button" disabled={packIndex === 0}
                onClick={() => setPackIndex(packIndex - 1)}>Anterior</button>
              <p aria-live="polite">Sobre {packIndex + 1} de {packCount}</p>
              <button className="glass-button" type="button" disabled={packIndex === packCount - 1}
                onClick={() => setPackIndex(packIndex + 1)}>Siguiente</button>
            </nav>
          )}
          <ul className="pack-results-container" aria-label="Figuritas del sobre">
            {selectedCards.map(card => (
              <PackSticker key={card.fig_id} card={card} image={stickerImageFor(card, catalogue)} />
            ))}
          </ul>
          <button className="buy-button" type="button" onClick={() => {
            setPackIndex(0);
            setQuantityInput('1');
            setOrder(null);
          }}>Comprar más sobres</button>
        </>
      ) : (
        <>
          <div className="pack-quantity">
            <label htmlFor="pack-quantity">Cantidad de sobres</label>
            <input id="pack-quantity" className="glass-input" type="number" min="1" max={Math.max(1, maxPacks)} step="1"
              value={quantityInput} onChange={event => setQuantityInput(event.target.value)}
              disabled={Boolean(order) || maxPacks < 1} aria-describedby="pack-allowance"
              aria-invalid={!affordable && maxPacks > 0 && !order} />
            <p id="pack-allowance">{maxPacks === 0 ? 'Necesitás 500 PTS para abrir un sobre.' : `Saldo para ${maxPacks} ${maxPacks === 1 ? 'sobre' : 'sobres'}.`}</p>
          </div>
          <button className={`pack-wrapper${isOpening ? ' opening' : ''}`} type="button"
            aria-label={`Sobre cerrado. ${actionLabel}`} onClick={handleBuyPack} disabled={!canOpen}>
            <span className="pack-front">
              <img src="/assets/ui/sobre_cerrado.png" alt="Sobre cerrado del Mundial 2026" width="926" height="1184" />
            </span>
            <span className="pack-back" aria-hidden="true">StickerChain Holographic</span>
          </button>
          <button className="buy-button" type="button" onClick={handleBuyPack} disabled={!canOpen}>
            {isOpening ? <><span className="loading-spinner"></span> Confirmando compra…</> : actionLabel}
          </button>
        </>
      )}

      {message && <p role="status">{message}</p>}
      {error && <div role="alert" className="error-message">{error}</div>}
    </div>
  );
};

export default PackOpener;
