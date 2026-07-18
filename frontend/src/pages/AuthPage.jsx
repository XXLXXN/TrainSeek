import { ArrowRight, Eye, EyeOff, KeyRound, LockKeyhole, UserRound } from "lucide-react";
import { useState } from "react";

import { AppHeader } from "../components/AppHeader.jsx";

export function AuthPage({ bootstrap }) {
  const { error, mode, nextUrl, urls } = bootstrap;
  const isLogin = mode === "login";
  const [showPassword, setShowPassword] = useState(false);

  return (
    <>
      <AppHeader currentUser={null} isAdmin={false} urls={urls} />
      <main className="auth-layout">
        <section className="auth-panel">
          <div className="auth-icon"><KeyRound size={24} /></div>
          <h1>{isLogin ? "登录 TrainSeek" : "创建账号"}</h1>
          {!isLogin ? <p>注册后即可使用自然语言筛选路线。</p> : null}
          {error ? <div className="inline-alert">{error}</div> : null}
          <form className="auth-form" method="post">
            <input type="hidden" name="next" defaultValue={nextUrl} />
            <label className="field">
              <span className="field-label">账号</span>
              <span className="input-shell"><UserRound size={17} /><input name="username" autoComplete="username" required maxLength="64" autoFocus /></span>
            </label>
            <label className="field">
              <span className="field-label">密码</span>
              <span className="input-shell">
                <LockKeyhole size={17} />
                <input name="password" type={showPassword ? "text" : "password"} autoComplete={isLogin ? "current-password" : "new-password"} required minLength="6" />
                <button className="password-toggle" type="button" onClick={() => setShowPassword((value) => !value)} title={showPassword ? "隐藏密码" : "显示密码"} aria-label={showPassword ? "隐藏密码" : "显示密码"} aria-pressed={showPassword}>
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </span>
            </label>
            <button className="auth-submit" type="submit">{isLogin ? "登录" : "注册并登录"}<ArrowRight size={17} /></button>
          </form>
          <p className="auth-switch">
            {isLogin ? "还没有账号？" : "已有账号？"}
            <a href={isLogin ? urls.register : urls.login}>{isLogin ? "立即注册" : "去登录"}</a>
          </p>
        </section>
      </main>
    </>
  );
}
