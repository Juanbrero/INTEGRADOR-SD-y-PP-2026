import { useCallback, useEffect, useRef, useState } from 'react';
import { Html5QrcodeScanner } from 'html5-qrcode';
import { signedRequest, waitForConfirmation } from '../utils/api';
import { Camera, CheckCircle, XCircle } from 'lucide-react';

export default function QRScanner({ privateKey, publicKeyPem, onSuccess }) {
    const [scanState, setScanState] = useState('scanning'); // 'scanning', 'processing', 'success', 'error'
    const [message, setMessage] = useState('');
    const [qrText, setQrText] = useState('');
    const processing = useRef(false);

    const handleQRData = useCallback(async (text) => {
        if (processing.current) return;
        processing.current = true;
        setScanState('processing');
        setMessage('Validando el código con el coordinador.');

        let receipt;
        try {
            const qr = JSON.parse(text);
            if (!qr?.nonce || !qr?.firma_hmac) throw new Error('El código QR tiene un formato inválido.');
            receipt = await signedRequest('/smart_contracts/mint_points', privateKey, publicKeyPem, {
                nonce: qr.nonce, firma_hmac: qr.firma_hmac,
            });
            setMessage(receipt.message);
        } catch (err) {
            setScanState('error');
            setMessage(err instanceof SyntaxError ? 'Pegá el JSON completo del código QR.' : err.message);
            return;
        }

        const confirmed = await waitForConfirmation(receipt.operation_id).catch(() => false);
        setScanState(confirmed ? 'success' : 'pending');
        setMessage(confirmed ? 'El bloque confirmó tus 500 PTS.' : 'El canje fue recibido y sigue pendiente de confirmación.');
        if (confirmed) onSuccess?.();
    }, [privateKey, publicKeyPem, onSuccess]);

    useEffect(() => {
        if (scanState !== 'scanning') return;
        const scanner = new Html5QrcodeScanner(
            'reader', { fps: 10, qrbox: { width: 250, height: 250 } }, false,
        );
        scanner.render(handleQRData, () => {});
        return () => {
            scanner.clear().catch(err => console.error('Error cerrando el lector:', err));
        };
    }, [scanState, handleQRData]);

    const resetScanner = () => {
        processing.current = false;
        setScanState('scanning');
        setMessage('');
        setQrText('');
    };

    return (
        <div style={{ maxWidth: '600px', margin: '0 auto', textAlign: 'center' }}>
            <h2 style={{ fontSize: '1.8rem', marginBottom: '10px', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '10px' }}>
                <Camera color="var(--accent)" /> Escáner de Recompensas
            </h2>
            <p style={{ color: 'var(--text-muted)', marginBottom: '30px' }}>
                Escaneá el código QR físico impreso en tu paquete promocional para canjear PTS en la Blockchain.
            </p>

            <div className="glass-panel" style={{ padding: '20px', minHeight: '350px', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
                
                {scanState === 'scanning' && (
                    <>
                        <div id="reader" style={{ width: '100%', overflow: 'hidden', borderRadius: '12px' }} />
                        <form style={{ display: 'grid', gap: 8, marginTop: 16 }} onSubmit={event => {
                            event.preventDefault();
                            handleQRData(qrText);
                        }}>
                            <label htmlFor="qr-code-json">JSON del código QR</label>
                            <textarea id="qr-code-json" className="glass-input" value={qrText}
                                onChange={event => setQrText(event.target.value)} />
                            <button className="glass-button" disabled={!qrText.trim()}>Canjear código</button>
                        </form>
                    </>
                )}

                {scanState === 'processing' && (
                    <div className="animate-fade-in">
                        <div className="loading-spinner" style={{ width: '50px', height: '50px', borderWidth: '5px', borderColor: 'var(--primary)', borderTopColor: 'transparent', margin: '0 auto 20px' }}></div>
                        <h3 style={{ color: 'var(--primary)' }}>Validando Transacción...</h3>
                        <p style={{ color: 'var(--text-muted)', marginTop: '10px' }}>{message}</p>
                    </div>
                )}

                {(scanState === 'success' || scanState === 'pending') && (
                    <div className="animate-fade-in">
                        <CheckCircle size={80} color="#10b981" style={{ margin: '0 auto 20px' }} />
                        <h3 style={{ color: '#10b981', fontSize: '1.5rem', marginBottom: '10px' }}>{scanState === 'success' ? 'Canje confirmado' : 'Canje pendiente'}</h3>
                        <p>{message}</p>
                        <button onClick={resetScanner} className="glass-button" style={{ marginTop: '30px' }}>
                            Canjear otro código
                        </button>
                    </div>
                )}

                {scanState === 'error' && (
                    <div className="animate-fade-in">
                        <XCircle size={80} color="#ef4444" style={{ margin: '0 auto 20px' }} />
                        <h3 style={{ color: '#ef4444', fontSize: '1.5rem', marginBottom: '10px' }}>Transacción Rechazada</h3>
                        <p style={{ color: '#fca5a5' }}>{message}</p>
                        <button onClick={resetScanner} className="glass-button" style={{ marginTop: '30px', background: 'rgba(239, 68, 68, 0.2)' }}>
                            Intentar de nuevo
                        </button>
                    </div>
                )}

            </div>

            {/* Estilos locales para inyectar en la librería html5-qrcode */}
            <style>{`
                #reader__scan_region {
                    background: transparent;
                }
                #reader__dashboard_section_csr button {
                    background-color: var(--primary);
                    color: white;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 8px;
                    cursor: pointer;
                    margin: 5px;
                }
                #reader__dashboard_section_swaplink {
                    color: var(--accent);
                    text-decoration: none;
                }
            `}</style>
        </div>
    );
}
