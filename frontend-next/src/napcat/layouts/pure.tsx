// Adapted from NapCat WebUI layouts/pure.tsx (MIT, bietiaop).
export default function PureLayout ({
  children,
  dark,
}: {
  dark: boolean
  children: React.ReactNode
}) {
  return (
    <div className={`nw-login relative flex flex-col ${dark ? 'dark' : ''}`}>
      <main className='flex-grow w-full flex flex-col justify-center items-center'>
        {children}
      </main>
    </div>
  );
}
