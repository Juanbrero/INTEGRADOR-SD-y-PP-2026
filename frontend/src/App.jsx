import { useState } from 'react';
import WalletAuth from './components/WalletAuth';
import Dashboard from './components/Dashboard';

export default function App() {
  const [wallet, setWallet] = useState(null);

  const handleLogin = (walletData) => {
    console.log("Logged in with alias:", walletData.alias);
    setWallet(walletData);
  };

  const handleLogout = () => {
    setWallet(null);
  };

  return (
    <>
      <header className="site-header">
        <div className="nav-brand">🏆 StickerChain '26</div>
        {wallet && (
          <div className="header-wallet">
            <span>{wallet.alias}</span>
            <button type="button" onClick={handleLogout} className="glass-button">
              Salir
            </button>
          </div>
        )}
      </header>

      <main className="app-container">
        {wallet ? <Dashboard wallet={wallet} /> : <WalletAuth onLogin={handleLogin} />}
      </main>
    </>
  );
}
