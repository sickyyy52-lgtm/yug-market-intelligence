const WHATSAPP_URL = 'https://wa.me/918686300349'

function WhatsAppIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 32 32"
      className="h-5 w-5 sm:h-6 sm:w-6"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <path
        d="M16 4.267c-6.484 0-11.733 5.25-11.733 11.733 0 2.066.542 4.08 1.57 5.852L4.267 27.733l6.016-1.538A11.68 11.68 0 0 0 16 27.733c6.484 0 11.733-5.25 11.733-11.733S22.484 4.267 16 4.267Zm0 21.566a9.78 9.78 0 0 1-4.984-1.367l-.356-.212-3.57.912.952-3.48-.231-.365A9.747 9.747 0 0 1 6.267 16c0-5.367 4.365-9.733 9.733-9.733 5.369 0 9.733 4.366 9.733 9.733 0 5.367-4.364 9.833-9.733 9.833Z"
        fill="white"
        opacity="0.96"
      />
      <path
        d="M21.34 18.887c-.293-.147-1.731-.854-1.999-.952-.268-.098-.463-.147-.658.147-.195.294-.755.952-.926 1.147-.171.195-.341.22-.634.073-.293-.146-1.237-.456-2.356-1.454-.871-.774-1.458-1.73-1.629-2.022-.171-.294-.018-.452.128-.599.131-.131.293-.342.439-.513.147-.17.195-.293.293-.488.098-.195.049-.366-.024-.513-.073-.146-.658-1.583-.902-2.169-.238-.572-.48-.494-.658-.503l-.561-.01c-.195 0-.512.073-.78.366-.268.293-1.024 1-.024 2.438 0 1.438 1.048 2.828 1.194 3.023.146.195 2.062 3.149 5 4.414.698.302 1.243.483 1.668.619.702.224 1.341.192 1.847.117.563-.084 1.731-.707 1.975-1.39.244-.682.244-1.267.171-1.39-.073-.122-.268-.195-.561-.341Z"
        fill="white"
      />
    </svg>
  )
}

export function WhatsAppButton() {
  return (
    <a
      href={WHATSAPP_URL}
      target="_blank"
      rel="noreferrer"
      aria-label="Chat with us on WhatsApp"
      title="Chat on WhatsApp"
      className="group fixed bottom-[5.75rem] right-4 z-20 inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/20 bg-[linear-gradient(180deg,#33E06F_0%,#25D366_58%,#1FB857_100%)] text-white shadow-[0_12px_28px_rgba(20,120,58,0.26),0_3px_10px_rgba(37,211,102,0.18)] transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 hover:shadow-[0_16px_34px_rgba(20,120,58,0.3),0_6px_14px_rgba(37,211,102,0.2)] active:translate-y-0 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#25D366]/55 focus-visible:ring-offset-2 sm:bottom-6 sm:right-6 sm:h-14 sm:w-14"
    >
      <span
        aria-hidden="true"
        className="absolute inset-[1px] rounded-full bg-[radial-gradient(circle_at_30%_28%,rgba(255,255,255,0.28),rgba(255,255,255,0.02)_46%),linear-gradient(180deg,rgba(255,255,255,0.12),rgba(255,255,255,0))]"
      />
      <span
        aria-hidden="true"
        className="absolute inset-[5px] rounded-full border border-white/18"
      />
      <span className="relative flex items-center justify-center transition-transform duration-200 ease-out group-hover:scale-[1.03]">
        <WhatsAppIcon />
      </span>
    </a>
  )
}
