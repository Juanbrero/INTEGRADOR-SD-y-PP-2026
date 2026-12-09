import { signPayload } from './cryptoUtils';

export const BASE_URL = import.meta.env.VITE_BACKEND_URL || '/proxy-api';

export async function request(path, options) {
    const response = await fetch(`${BASE_URL}${path}`, options);
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) {
        const error = new Error(typeof data?.detail === 'string'
            ? data.detail : `El coordinador respondió con HTTP ${response.status}.`);
        error.status = response.status;
        throw error;
    }
    return data;
}

export async function signedRequest(path, privateKey, publicKey, payload) {
    const signature = await signPayload(privateKey, payload);
    return request(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ public_key: publicKey, payload, signature }),
    });
}

export async function waitForConfirmation(id) {
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
        const operation = await request(`/operations/${id}`, { signal: AbortSignal.timeout(4000) });
        if (operation.status === 'confirmed') return true;
        await new Promise(resolve => setTimeout(resolve, 600));
    }
    return false;
}
