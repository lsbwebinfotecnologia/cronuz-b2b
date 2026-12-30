'use client';

import { 
  Users, 
  Settings, 
  Package, 
  FileText,
  ChevronRight,
  LogOut,
  Megaphone,
  ShoppingBag,
  ChevronDown,
  Layers,
  MonitorSmartphone,
  Inbox,
  Plug,
  RefreshCw,
  Shield,
  DollarSign,
  Wallet,
  Landmark,
  BarChart3,
  LayoutGrid,
  Tag,
  FolderTree,
  SlidersHorizontal,
  Ticket,
  Store,
  Menu,
  ListTodo,
  UserCheck,
  Briefcase,
  Building2,
  ClipboardList,
  Receipt,
  Zap,
  PackageCheck,
  Bell,
  ScanBarcode,
  Globe,
  DatabaseZap,
  CreditCard,
  Feather,
  Boxes,
  Truck,
  BookOpen,
  GraduationCap,
  Sparkles,
  Coffee,
  UtensilsCrossed,
  QrCode,
  MapPin,
  Wrench,
  Send,
  PanelLeftClose,
  PanelLeftOpen
} from 'lucide-react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { cn } from '@/lib/utils';
import { motion, AnimatePresence } from 'framer-motion';
import { removeToken, getUser, getToken } from '@/lib/auth';
import { useEffect, useState, useRef } from 'react';
import { getImageUrl } from '@/lib/image_helper';

type NavItem = {
  name: string;
  href: string;
  icon: any;
  subItems?: { name: string; href: string; icon?: any; }[];
  badge?: number;
};

type UserData = {
  id?: number;
  type?: string;
  name?: string;
  email?: string;
  company_id?: number;
  company_name?: string;
  allowed_modules?: string[] | null;
  initial_page?: string | null;
  sidebar_collapsed?: boolean;
};

const masterNavigation: NavItem[] = [
  { name: 'Parceiros', href: '/companies', icon: Users },
  { name: 'Acessos & Sessões', href: '/master/sessions', icon: UserCheck },
  { name: 'Logs Busca Preço', href: '/master/product-search-logs', icon: ScanBarcode },
  { name: 'Sites Institucionais', href: '/hosted-sites', icon: Globe },
  {
    name: 'Hub Sync Bookinfo',
    href: '/settings/bookinfo-sync',
    icon: RefreshCw,
    subItems: [
      { name: 'Automação Vendas', href: '/settings/bookinfo-sync' },
      { name: 'Automação Compras', href: '/bookinfo/purchases/automation' },
      { name: 'Metadados Globais (Busca Preço)', href: '/master/bookinfo-metadata' },
    ]
  },
  { name: 'Integradores', href: '/system-integrators', icon: Layers },
  { name: 'Leads', href: '/leads', icon: Inbox },
  { name: 'Atualizações', href: '/changelog', icon: FileText },
];

const sellerNavigation: NavItem[] = [
  { 
    name: 'Produtos', 
    href: '/products', 
    icon: Package,
    subItems: [
      { name: 'Catálogo', href: '/products', icon: LayoutGrid },
      { name: 'Marcas', href: '/products/brands', icon: Tag },
      { name: 'Categorias', href: '/products/categories', icon: FolderTree },
      { name: 'Características', href: '/products/characteristics', icon: SlidersHorizontal }
    ]
  },
  {
    name: 'Serviços',
    href: '/services',
    icon: Briefcase,
    subItems: [
      { name: 'Catálogo de Serviços', href: '/services', icon: LayoutGrid },
      { name: 'Ordens de Serviço', href: '/services/orders', icon: ClipboardList }
    ]
  },
  { 
    name: 'Pedidos', 
    href: '/orders', 
    icon: ShoppingBag,
    subItems: [
      { name: 'Gestão de Pedidos', href: '/orders', icon: ShoppingBag },
      { name: 'Mesa de Pedidos', href: '/orders/intake', icon: Layers }
    ]
  },
  { 
    name: 'Propostas', 
    href: '/proposals', 
    icon: FileText,
    subItems: [
      { name: 'Serviços', href: '/proposals', icon: Wrench },
      { name: 'Comercial', href: '/proposals/commercial', icon: ShoppingBag },
    ]
  },
  { 
    name: 'Empresas', 
    href: '/customers', 
    icon: Users,
    subItems: [
      { name: 'Listagem e Cadastro', href: '/customers', icon: Users },
      { name: 'Grupos de Clientes', href: '/customers/groups', icon: Layers }
    ]
  },
  { 
    name: 'Marketing', 
    href: '/promotions', 
    icon: Megaphone,
    subItems: [
       { name: 'Promoções', href: '/promotions', icon: Ticket },
       { name: 'Vitrines da Loja', href: '/marketing/showcases', icon: Store },
       { name: 'Vitrines Dinâmicas', href: '/marketing/dynamic-showcases', icon: Sparkles },
       { name: 'Menu de Navegação', href: '/marketing/navigation', icon: Menu }
    ]
  },
  {
    name: 'Bookinfo',
    href: '/bookinfo/orders',
    icon: Layers,
    subItems: [
       { name: 'Bookinfo (Pedidos Venda)', href: '/bookinfo/orders' },
       { name: 'Campanhas (Planilhas)', href: '/bookinfo/campaigns' },
       { name: 'Bookinfo (Pedidos Compra)', href: '/bookinfo/purchases' },
       { name: 'Automação de Compras', href: '/bookinfo/purchases/automation' }
    ]
  },
  { name: 'Vendedores/Rep', href: '/agents', icon: MonitorSmartphone },
  { name: 'Configurações', href: '/settings', icon: Settings },
];

const agentNavigation: NavItem[] = [
  { name: 'PDV', href: '/pdv', icon: MonitorSmartphone },
  { name: 'Empresas', href: '/customers', icon: Users },
  { name: 'Pedidos', href: '/orders', icon: ShoppingBag },
  { name: 'Propostas', href: '/proposals', icon: FileText },
];

interface SidebarProps {
  isMobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export function Sidebar({ isMobileOpen = false, onCloseMobile }: SidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<UserData | null>(null);
  const [openMenus, setOpenMenus] = useState<Record<string, boolean>>({});
  const [usesHorus, setUsesHorus] = useState(false);
  const [usesBookinfo, setUsesBookinfo] = useState(false);
  const [bookinfoCampaignsEnabled, setBookinfoCampaignsEnabled] = useState(false);
  const [moduleProducts, setModuleProducts] = useState(true);
  const [moduleOrders, setModuleOrders] = useState(true);
  const [moduleCustomers, setModuleCustomers] = useState(true);
  const [moduleMarketing, setModuleMarketing] = useState(false);
  const [moduleSubscriptions, setModuleSubscriptions] = useState(false);
  const [modulePdv, setModulePdv] = useState(false);
  const [pdvHorusSyncEnabled, setPdvHorusSyncEnabled] = useState(true);
  const [moduleAgents, setModuleAgents] = useState(false);

  const [moduleFinancial, setModuleFinancial] = useState(false);
  const [moduleServices, setModuleServices] = useState(false);
  const [moduleCommercial, setModuleCommercial] = useState(false);
  const [moduleProposals, setModuleProposals] = useState(false);
  const [moduleLogisticaHorus, setModuleLogisticaHorus] = useState(false);
  const [moduleDropship, setModuleDropship] = useState(false);
  const [moduleNotifications, setModuleNotifications] = useState(false);
  const [moduleBuscaPreco, setModuleBuscaPreco] = useState(false);
  const [moduleHorusSql, setModuleHorusSql] = useState(false);
  const [horusSqlVindiBaixa, setHorusSqlVindiBaixa] = useState(false);
  const [horusSqlConciliadorPadrao, setHorusSqlConciliadorPadrao] = useState(false);
  const [horusSqlPedidos, setHorusSqlPedidos] = useState(true);
  const [horusSqlDbm, setHorusSqlDbm] = useState(false);
  const [horusSqlAnaliseItens, setHorusSqlAnaliseItens] = useState(false);
  const [horusSqlCompras, setHorusSqlCompras] = useState(false);
  const [horusSqlRelatoriosDinamicos, setHorusSqlRelatoriosDinamicos] = useState(false);
  const [horusSqlConsignacaoFornecedores, setHorusSqlConsignacaoFornecedores] = useState(false);
  const [horusSqlFinanceiroDia, setHorusSqlFinanceiroDia] = useState(false);
  const [horusSqlFechamentoEventos, setHorusSqlFechamentoEventos] = useState(false);
  const [horusSqlPrecificacaoPdv, setHorusSqlPrecificacaoPdv] = useState(false);
  const [horusSqlDashboardVendas, setHorusSqlDashboardVendas] = useState(false);
  const [paymentProvidersEnabled, setPaymentProvidersEnabled] = useState<string[]>([]);
  const [moduloAutoresAtivo, setModuloAutoresAtivo] = useState(false);
  const [hasInventoryModule, setHasInventoryModule] = useState(false);
  const [moduleEditorial, setModuleEditorial] = useState(false);
  const [moduleSchools, setModuleSchools] = useState(false);
  const [moduleCafeteria, setModuleCafeteria] = useState(false);
  const [moduleEncomendas, setModuleEncomendas] = useState(false);
  const [moduleOrderIntake, setModuleOrderIntake] = useState(false);
  const [moduleB2cStorefront, setModuleB2cStorefront] = useState(false);
  const [moduleMercadolivre, setModuleMercadolivre] = useState(false);
  const [moduleEstantevirtual, setModuleEstantevirtual] = useState(false);
  const [moduleEventManagement, setModuleEventManagement] = useState(false);
  const [unreadLeads, setUnreadLeads] = useState(0);
  const [companyLogo, setCompanyLogo] = useState<string | null>(null);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [hoveredFlyout, setHoveredFlyout] = useState<{ item: NavItem; top: number } | null>(null);
  const flyoutCloseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const _settingsFetchedRef = useRef(false);
  const _prefsSyncedRef = useRef(false);

  const getCollapseStorageKey = (u?: UserData | null) =>
    `cronuz_sidebar_collapsed_${u?.id || u?.email || 'default'}`;

  useEffect(() => {
    const currentUser = getUser();
    if (!currentUser) return;
    try {
      const savedLocal = localStorage.getItem(getCollapseStorageKey(currentUser));
      if (savedLocal === 'true' || savedLocal === 'false') {
        setIsCollapsed(savedLocal === 'true');
      } else if (typeof currentUser.sidebar_collapsed === 'boolean') {
        setIsCollapsed(currentUser.sidebar_collapsed);
      }
    } catch {}

    if (!_prefsSyncedRef.current) {
      _prefsSyncedRef.current = true;
      const tokenStr = getToken();
      if (tokenStr) {
        fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/users/me/ui-preferences`, {
          headers: { Authorization: `Bearer ${tokenStr}` },
        })
          .then((r) => (r.ok ? r.json() : null))
          .then((d) => {
            if (d && typeof d.sidebar_collapsed === 'boolean') {
              const localVal = localStorage.getItem(getCollapseStorageKey(currentUser));
              if (localVal === null) {
                setIsCollapsed(d.sidebar_collapsed);
                try {
                  localStorage.setItem(getCollapseStorageKey(currentUser), String(d.sidebar_collapsed));
                } catch {}
              }
            }
          })
          .catch(() => {});
      }
    }
  }, []);

  const handleToggleCollapse = async () => {
    const next = !isCollapsed;
    setIsCollapsed(next);
    setHoveredFlyout(null);
    const currentUser = user || getUser();
    try {
      localStorage.setItem(getCollapseStorageKey(currentUser), String(next));
    } catch {}
    try {
      const tokenStr = getToken();
      if (tokenStr) {
        await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/users/me/ui-preferences`, {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${tokenStr}`,
          },
          body: JSON.stringify({ sidebar_collapsed: next }),
        });
      }
    } catch {}
  };

  const openFlyout = (item: NavItem, el: HTMLElement) => {
    if (flyoutCloseTimerRef.current) {
      clearTimeout(flyoutCloseTimerRef.current);
      flyoutCloseTimerRef.current = null;
    }
    const rect = el.getBoundingClientRect();
    const maxTop = typeof window !== 'undefined' ? Math.max(12, window.innerHeight - 280) : rect.top;
    setHoveredFlyout({ item, top: Math.min(rect.top, maxTop) });
  };

  const scheduleCloseFlyout = () => {
    if (flyoutCloseTimerRef.current) clearTimeout(flyoutCloseTimerRef.current);
    flyoutCloseTimerRef.current = setTimeout(() => {
      setHoveredFlyout(null);
    }, 160);
  };

  useEffect(() => {
    const currentUser = getUser();
    setUser(currentUser);
    const isSeller = currentUser?.type === 'SELLER';
    if (isSeller) {
       const initialOpen: Record<string, boolean> = {};
       sellerNavigation.forEach(item => {
           if (item.subItems && item.subItems.some(sub => pathname.startsWith(sub.href === '/products' ? '/products/' : sub.href) || pathname === sub.href)) {
               initialOpen[item.name] = true;
           }
           if (item.name === 'Empresas' && pathname.startsWith('/customers')) {
               initialOpen[item.name] = true;
           }
           if (item.name === 'Propostas' && pathname.startsWith('/proposals')) {
               initialOpen[item.name] = true;
           }
       });
       if (pathname.startsWith('/financial')) initialOpen['Financeiro'] = true;
       if (pathname.startsWith('/subscriptions') || pathname.startsWith('/subscribers')) initialOpen['Assinaturas'] = true;
       if (pathname.startsWith('/horus-direct') || pathname.startsWith('/dbm')) initialOpen['Horus Direct'] = true;
       if (pathname.startsWith('/editorial')) initialOpen['Editorial'] = true;
       if (pathname.startsWith('/schools')) initialOpen['Escolas & Eventos'] = true;
       if (pathname.startsWith('/cafeteria')) initialOpen['Cafeteria'] = true;
       if (pathname.startsWith('/product-search') || pathname.startsWith('/addressing')) initialOpen['Busca Preço'] = true;
       if (pathname.startsWith('/b2c-storefront') || pathname.startsWith('/products')) initialOpen['B2C'] = true;
       if (pathname.startsWith('/mercadolivre') || pathname.startsWith('/estantevirtual')) initialOpen['Marketplace'] = true;
       if (pathname.startsWith('/pdv')) initialOpen['PDV'] = true;
       setOpenMenus(initialOpen);
       
       const fetchSettings = async () => {
         try {
           const tokenStr = getToken();
           const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/dashboard/metrics`, {
              headers: { 'Authorization': `Bearer ${tokenStr}` }
           });
            if (res.ok) {
               const data = await res.json();
               setUsesHorus(data.uses_horus || false);
               setUsesBookinfo(data.uses_bookinfo || false);
               setBookinfoCampaignsEnabled(data.bookinfo_campaigns_enabled || false);
               setModuleProducts(data.module_products ?? true);
               setModuleOrders(data.module_orders ?? true);
               setModuleCustomers(data.module_customers ?? true);
               setModuleMarketing(data.module_marketing || false);
               setModuleSubscriptions(data.module_subscriptions || false);
               setModulePdv(data.module_pdv || false);
               setPdvHorusSyncEnabled(data.pdv_horus_sync_enabled || false);
               if (data.user_allowed_modules !== undefined) {
                 setUser((prev: any) => prev ? { ...prev, allowed_modules: data.user_allowed_modules } : prev);
               }
               setModuleAgents(data.module_agents || false);

               setModuleFinancial(data.module_financial || false);
               setModuleServices(data.module_services || false);
               setModuleCommercial(data.module_commercial || false);
               setModuleProposals(data.module_proposals || false);
               setModuleLogisticaHorus(data.module_logistica_horus || false);
               setModuleDropship(data.module_dropship || false);
               setModuleNotifications(data.module_notifications || false);
               setModuleBuscaPreco(data.module_busca_preco || false);
               setModuleHorusSql(data.module_horus_sql || false);
               setHorusSqlVindiBaixa(data.horus_sql_feature_vindi_baixa || false);
               setHorusSqlConciliadorPadrao(data.horus_sql_feature_conciliador_padrao || false);
               setHorusSqlPedidos(data.horus_sql_feature_pedidos || false);
               setHorusSqlDbm(data.horus_sql_feature_dbm || false);
               setHorusSqlAnaliseItens(data.horus_sql_feature_analise_itens || false);
               setHorusSqlCompras(data.horus_sql_feature_compras || false);
               setHorusSqlRelatoriosDinamicos(data.horus_sql_feature_relatorios_dinamicos || false);
               setHorusSqlConsignacaoFornecedores(data.horus_sql_feature_consignacao_fornecedores || false);
               setHorusSqlFinanceiroDia(data.horus_sql_feature_financeiro_dia || false);
               setHorusSqlFechamentoEventos(data.horus_sql_feature_fechamento_eventos || false);
               setHorusSqlPrecificacaoPdv(data.horus_sql_feature_precificacao_pdv || false);
               setHorusSqlDashboardVendas(data.horus_sql_feature_dashboard_vendas || false);
               setPaymentProvidersEnabled(Array.isArray(data.payment_providers_enabled) ? data.payment_providers_enabled : []);
               setModuloAutoresAtivo(data.modulo_autores_ativo || false);
               setHasInventoryModule(data.has_inventory_module || false);
               setModuleEditorial(data.module_editorial || false);
               setModuleSchools(data.module_schools || false);
               setModuleCafeteria(data.module_cafeteria || false);
               setModuleEncomendas(data.module_encomendas || false);
               setModuleOrderIntake(data.module_order_intake || false);
               setModuleB2cStorefront(data.module_b2c_storefront || false);
               setModuleMercadolivre(data.module_mercadolivre || false);
               setModuleEstantevirtual(data.module_estantevirtual || false);
               setModuleEventManagement(data.module_event_management || false);
               if (data.company_logo) setCompanyLogo(data.company_logo);
            }
         } catch (e) {}
       };
       fetchSettings();

    } else if (currentUser?.type === 'MASTER') {
       const fetchLeadsSummary = async () => {
         try {
           const tokenStr = getToken();
           const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/leads/summary`, {
              headers: { 'Authorization': `Bearer ${tokenStr}` }
           });
           if (res.ok) {
              const data = await res.json();
              setUnreadLeads(data.new || 0);
           }
         } catch(e) {}
       };
       fetchLeadsSummary();
       window.addEventListener('lead_status_updated', fetchLeadsSummary);
       return () => window.removeEventListener('lead_status_updated', fetchLeadsSummary);
    } else if (currentUser?.type === 'MASTER') {
       const initialOpen: Record<string, boolean> = {};
       masterNavigation.forEach(item => {
           if (item.subItems && item.subItems.some(sub => pathname.startsWith(sub.href) || pathname === sub.href)) {
               initialOpen[item.name] = true;
           }
       });
       setOpenMenus(initialOpen);
    }
  }, [pathname]);

  const toggleMenu = (name: string) => {
    setOpenMenus(prev => ({ ...prev, [name]: !prev[name] }));
  };

  const filteredSellerNavigation = [...sellerNavigation.filter(nav => {
    if (!moduleProducts && nav.name === 'Produtos') return false;
    if (!moduleOrders && !moduleOrderIntake && nav.name === 'Pedidos') return false;
    if (!moduleCustomers && nav.name === 'Empresas') return false;
    if (!moduleMarketing && nav.name === 'Marketing') return false;
    if (!usesBookinfo && nav.name === 'Bookinfo') return false;
    if (!moduleAgents && nav.href === '/agents') return false;
    if (!moduleServices && nav.name === 'Serviços') return false;
    if (!moduleProposals && nav.name === 'Propostas') return false;
    return true;
  })].map(nav => {
    if (nav.name === 'Pedidos') {
      if (moduleOrders && moduleOrderIntake) {
        return nav;
      } else if (moduleOrders && !moduleOrderIntake) {
        return {
          ...nav,
          href: '/orders',
          subItems: undefined
        };
      } else if (!moduleOrders && moduleOrderIntake) {
        return {
          ...nav,
          name: 'Mesa de Pedidos',
          href: '/orders/intake',
          subItems: undefined
        };
      }
    }
    if (nav.name === 'Marketing' && usesHorus) {
      return {
        ...nav,
        subItems: nav.subItems?.filter(sub => sub.name !== 'Promoções')
      };
    }
    if (nav.name === 'Bookinfo' && !bookinfoCampaignsEnabled) {
      return {
        ...nav,
        subItems: nav.subItems?.filter(sub => sub.href !== '/bookinfo/campaigns')
      };
    }

    return nav;
  });
  
  if (moduleCommercial) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, { 
       name: 'Políticas e Preços', 
       href: '/commercial-policies', 
       icon: Shield
    });
  }

  const coraEnabled = paymentProvidersEnabled.includes('CORA');
  const coraSubItems = [
    { name: 'Financeiro Cora', href: '/financial/cora', icon: Landmark },
    { name: 'Boletos Cora', href: '/financial/cora/boletos', icon: Receipt },
    ...(usesHorus ? [{ name: 'Notas Fiscais (Horus)', href: '/financial/cora/notas-fiscais', icon: FileText }] : []),
    { name: 'Monitor de Retorno', href: '/financial/cora/monitor', icon: RefreshCw },
  ];

  if (moduleFinancial) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, { 
       name: 'Financeiro', 
       href: '/financial', 
       icon: DollarSign,
       subItems: [
         { name: 'Lançamentos', href: '/financial', icon: Wallet },
         { name: 'Boletos Emitidos', href: '/financial/bank-slips', icon: Receipt },
         ...(horusSqlVindiBaixa ? [{ name: 'Conciliações (Horus)', href: '/horus-direct/financeiro-vindi', icon: RefreshCw }] : []),
         ...(horusSqlConciliadorPadrao ? [{ name: 'Conciliador (Modelos)', href: '/horus-direct/conciliador-padrao', icon: Layers }] : []),
         ...(coraEnabled ? coraSubItems : []),
         { name: 'Bancos & Cartões', href: '/financial/accounts', icon: Building2 },
         { name: 'Categorias', href: '/financial/categories', icon: FolderTree },
         { name: 'Relatórios & DRE', href: '/financial/reports', icon: BarChart3 }
       ]
    });
  } else if (coraEnabled) {
    // Seller sem o módulo Financeiro completo, mas com o Banco Cora habilitado pelo Master
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
       name: 'Financeiro Cora',
       href: '/financial/cora',
       icon: Landmark,
       subItems: [
         { name: 'Painel', href: '/financial/cora', icon: BarChart3 },
         { name: 'Boletos', href: '/financial/cora/boletos', icon: Receipt },
         { name: 'Notas Fiscais (Horus)', href: '/financial/cora/notas-fiscais', icon: FileText },
         { name: 'Monitor de Retorno', href: '/financial/cora/monitor', icon: RefreshCw },
       ]
    });
  }
  
  if (moduleSubscriptions) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, { 
       name: 'Assinaturas', 
       href: '/subscriptions', 
       icon: Layers,
       subItems: [
         { name: 'Planos e Landpages', href: '/subscriptions', icon: ListTodo },
         { name: 'Gestão de Assinaturas', href: '/subscribers', icon: UserCheck }
       ]
    });
  }

  if (moduleLogisticaHorus) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, { 
       name: 'Logística Horus', 
       href: '/logistics/conference', 
       icon: ClipboardList,
       subItems: [
         { name: 'Conferência', href: '/logistics/conference' },
         { name: 'Filiais do Seller', href: '/logistics/branches' }
       ]
    });
  }

  if (moduleDropship) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Dropship',
      href: '/orders/dropship',
      icon: PackageCheck,
      subItems: [
        { name: 'Pedidos Erdos', href: '/orders/dropship' },
        { name: 'Tabela de Preços', href: '/orders/dropship/price-table' },
        { name: 'Automação & Logs', href: '/orders/dropship/stock-logs' },
      ]
    });
  }

  if (moduleNotifications) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Notificações',
      href: '/notifications',
      icon: Bell,
    });
  }

  if (moduleBuscaPreco) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    const hasRestricted = user?.type === 'SELLER' && Array.isArray(user?.allowed_modules) && user.allowed_modules.length > 0;
    const bpSubItems: { name: string; href: string; icon?: any }[] = [];
    if (!hasRestricted || user?.allowed_modules?.includes('busca_preco')) {
      bpSubItems.push({ name: 'Busca de Preços', href: '/product-search', icon: ScanBarcode });
    }
    if (!hasRestricted || user?.allowed_modules?.includes('enderecamento') || user?.allowed_modules?.includes('busca_preco')) {
      bpSubItems.push({ name: 'Endereçamento', href: '/addressing', icon: MapPin });
    }
    if (bpSubItems.length > 0) {
      filteredSellerNavigation.splice(targetIndex, 0, {
        name: bpSubItems.length === 1 ? bpSubItems[0].name : 'Busca Preço',
        href: bpSubItems[0].href,
        icon: bpSubItems[0].icon || ScanBarcode,
        subItems: bpSubItems.length > 1 ? bpSubItems : undefined,
      });
    }
  }

  if (moduleHorusSql) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    const hasRestricted = user?.type === 'SELLER' && Array.isArray(user?.allowed_modules) && user.allowed_modules.length > 0;
    const canHorusSql = !hasRestricted || user?.allowed_modules?.includes('horus_sql') || user?.allowed_modules?.includes('logistics');
    const canHorusPedidos = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_pedidos'));
    const canHorusVindi = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_vindi_baixa'));
    const canHorusConciliador = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_conciliador_padrao'));
    const canAnaliseItens = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_analise_itens'));
    const canHorusCompras = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_compras'));
    const canHorusRelatorios = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_relatorios_dinamicos'));
    const canHorusConsignacao = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_consignacao_fornecedores'));
    const canFinanceiroDia = !hasRestricted || user?.allowed_modules?.includes('horus_financeiro_dia') || user?.allowed_modules?.includes('horus_financeiro_dia_baixar') || user?.allowed_modules?.includes('horus_financeiro_dia_editar') || user?.allowed_modules?.includes('horus_sql');
    const canFechamentoEventos = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_fechamento_eventos'));
    const canPrecificacaoPdv = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_precificacao_pdv'));
    const canDashboardVendas = canHorusSql || Boolean(user?.allowed_modules?.includes('horus_dashboard_vendas')) || Boolean(user?.allowed_modules?.includes('horus_dashboard_consig_fornecedores')) || Boolean(user?.allowed_modules?.includes('horus_dashboard_consig_clientes')) || Boolean(user?.allowed_modules?.includes('horus_dashboard_consig_exposicao'));
    const canDbm = !hasRestricted || user?.allowed_modules?.includes('dbm') || user?.allowed_modules?.includes('horus_sql');
    const subItems: { name: string; href: string; icon?: any }[] = [];
    if (horusSqlDashboardVendas && canDashboardVendas) {
      subItems.push({ name: 'Dashboard de Vendas', href: '/horus-direct/dashboard-vendas', icon: BarChart3 });
    }
    if (horusSqlPedidos && canHorusPedidos) {
      subItems.push({ name: 'Pedidos (Horus)', href: '/horus-direct/pedidos', icon: ShoppingBag });
      subItems.push({ name: 'Logs da Logística', href: '/horus-direct/logistica-logs', icon: Truck });
    }
    if (horusSqlVindiBaixa && canHorusVindi) {
      subItems.push({ name: 'Conciliações (Bancos)', href: '/horus-direct/financeiro-vindi', icon: CreditCard });
    }
    if (horusSqlConciliadorPadrao && canHorusConciliador) {
      subItems.push({ name: 'Conciliador (Modelos)', href: '/horus-direct/conciliador-padrao', icon: Layers });
    }
    if (horusSqlAnaliseItens && canAnaliseItens) {
      subItems.push({ name: 'Análise Itens', href: '/horus-direct/analise-itens', icon: BarChart3 });
    }
    if (horusSqlCompras && canHorusCompras) {
      subItems.push({ name: 'Compras (Horus)', href: '/horus-direct/compras', icon: Boxes });
    }
    if (horusSqlRelatoriosDinamicos && canHorusRelatorios) {
      subItems.push({ name: 'Relatórios Dinâmicos', href: '/horus-direct/relatorios-dinamicos', icon: Sparkles });
    }
    if (horusSqlConsignacaoFornecedores && canHorusConsignacao) {
      subItems.push({ name: 'Acertos Consignação', href: '/horus-direct/consignacao-fornecedores', icon: ClipboardList });
    }
    if (horusSqlFinanceiroDia && canFinanceiroDia) {
      subItems.push({ name: 'Financeiro do Dia', href: '/horus-direct/financeiro-dia', icon: Wallet });
    }
    if (horusSqlFechamentoEventos && canFechamentoEventos) {
      subItems.push({ name: 'Fechamento de Eventos', href: '/horus-direct/fechamento-eventos', icon: Ticket });
    }
    if (horusSqlPrecificacaoPdv && canPrecificacaoPdv) {
      subItems.push({ name: 'Precificação de PDV', href: '/horus-direct/precificacao-pdv', icon: Tag });
    }
    if (horusSqlDbm && canDbm) {
      subItems.push({ name: 'DBM (Painel & CRM)', href: '/dbm', icon: LayoutGrid });
    }
    if (subItems.length === 0 && canHorusSql && !horusSqlPedidos && !horusSqlVindiBaixa && !horusSqlConciliadorPadrao && !horusSqlDbm && !horusSqlAnaliseItens && !horusSqlCompras && !horusSqlRelatoriosDinamicos && !horusSqlConsignacaoFornecedores && !horusSqlFinanceiroDia && !horusSqlFechamentoEventos && !horusSqlPrecificacaoPdv && !horusSqlDashboardVendas) {
      subItems.push({ name: 'Pedidos (Horus)', href: '/horus-direct/pedidos', icon: ShoppingBag });
    }
    if (subItems.length > 0) {
      filteredSellerNavigation.splice(targetIndex, 0, {
        name: 'Horus Direct',
        href: subItems[0].href,
        icon: DatabaseZap,
        subItems: subItems.length > 1 ? subItems : undefined
      });
    }
  }

  if (moduloAutoresAtivo) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Autores',
      href: '/authors',
      icon: Feather,
    });
  }

  if (hasInventoryModule) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Inventário',
      href: '/inventory',
      icon: Boxes,
    });
  }

  if (moduleEditorial) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Editorial',
      href: '/editorial',
      icon: BookOpen,
      subItems: [
        { name: 'Projeto Editorial', href: '/editorial', icon: LayoutGrid },
        { name: 'Configurar Fluxos', href: '/editorial/settings', icon: SlidersHorizontal }
      ]
    });
  }

  if (moduleSchools) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Escolas & Eventos',
      href: '/schools',
      icon: GraduationCap,
      subItems: [
        { name: 'Escolas', href: '/schools', icon: Building2 },
        { name: 'Passeios & Eventos', href: '/schools/events', icon: Ticket },
      ]
    });
  }

  if (moduleEventManagement) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Gerenc. Eventos',
      href: '/event-management',
      icon: Ticket,
      subItems: [
        { name: 'Central de Eventos', href: '/event-management', icon: LayoutGrid },
        { name: 'Modo Mobile & Portaria', href: '/event-management/mobile', icon: MonitorSmartphone },
      ]
    });
  }

  if (moduleCafeteria) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Cafeteria',
      href: '/cafeteria/tables',
      icon: Coffee,
      subItems: [
        { name: 'Mesas & Comandas', href: '/cafeteria/tables', icon: UtensilsCrossed },
        { name: 'Fila Barista (KDS)', href: '/cafeteria/kds', icon: Coffee },
        { name: 'Itens do Cardápio', href: '/cafeteria/products', icon: ShoppingBag },
        { name: 'Grupos & Opcionais', href: '/cafeteria/menu', icon: SlidersHorizontal },
      ]
    });
  }

  if (moduleEncomendas) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'Encomendas',
      href: '/encomendas',
      icon: Package,
    });
  }


  if (moduleB2cStorefront) {
    const ordersIndex = filteredSellerNavigation.findIndex(n => n.name === 'Pedidos' || n.name === 'Mesa de Pedidos');
    const targetIndex = ordersIndex !== -1 ? ordersIndex + 1 : 0;
    filteredSellerNavigation.splice(targetIndex, 0, {
      name: 'B2C',
      href: '/b2c-storefront',
      icon: Store,
      subItems: [
        { name: 'Produtos', href: '/products', icon: Package },
        { name: 'Categorias', href: '/b2c-storefront/categories', icon: FolderTree },
        { name: 'Clientes', href: '/b2c-storefront/customers', icon: Users },
        { name: 'Pedidos', href: '/b2c-storefront/orders', icon: ShoppingBag },
        { name: 'Cupons', href: '/b2c-storefront', icon: Ticket },
        { name: 'Promoções', href: '/b2c-storefront/promotions', icon: Tag },
        { name: 'Vitrines', href: '/b2c-storefront/showcases', icon: Sparkles },
        { name: 'Banners', href: '/b2c-storefront/banners', icon: Globe },
        { name: 'Configurações', href: '/b2c-storefront/settings', icon: Settings },
      ]
    });
  }

  if (moduleMercadolivre || moduleEstantevirtual) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    const hasRestricted = user?.type === 'SELLER' && Array.isArray(user?.allowed_modules) && user.allowed_modules.length > 0;
    const mktSubItems: { name: string; href: string; icon?: any }[] = [];

    if (moduleMercadolivre && (!hasRestricted || user?.allowed_modules?.includes('mercadolivre'))) {
      mktSubItems.push({ name: 'Mercado Livre', href: '/mercadolivre', icon: ShoppingBag });
    }
    if (moduleEstantevirtual && (!hasRestricted || user?.allowed_modules?.includes('estantevirtual'))) {
      mktSubItems.push({ name: 'Estante Virtual', href: '/estantevirtual', icon: BookOpen });
    }

    if (mktSubItems.length > 0) {
      filteredSellerNavigation.splice(targetIndex, 0, {
        name: 'Marketplace',
        href: mktSubItems[0].href,
        icon: ShoppingBag,
        subItems: mktSubItems,
      });
    }
  }

  if (modulePdv) {
    const settingsIndex = filteredSellerNavigation.findIndex(n => n.name === 'Configurações');
    const targetIndex = settingsIndex !== -1 ? settingsIndex : filteredSellerNavigation.length;
    const hasRestricted = user?.type === 'SELLER' && Array.isArray(user?.allowed_modules) && user.allowed_modules.length > 0;
    const pdvSubItems: { name: string; href: string; icon?: any }[] = [];
    if (!hasRestricted || user?.allowed_modules?.includes('pdv')) {
      pdvSubItems.push({ name: 'Frente de Caixa', href: '/pdv', icon: MonitorSmartphone });
    }
    if (pdvHorusSyncEnabled && (!hasRestricted || user?.allowed_modules?.includes('pdv_horus_sync'))) {
      pdvSubItems.push({ name: 'Sincronizar com Horus', href: '/pdv/horus-sync', icon: Send });
    }

    if (pdvSubItems.length > 0) {
      filteredSellerNavigation.splice(targetIndex, 0, {
        name: 'PDV',
        href: pdvSubItems[0].href,
        icon: MonitorSmartphone,
        subItems: pdvSubItems,
      });
    }
  }

  const dynamicMasterNavigation = masterNavigation.map(item => {
    if (item.name === 'Leads') {
      return { ...item, badge: unreadLeads };
    }
    return item;
  });

  const filteredAgentNavigation = agentNavigation.filter(nav => {
    if (!moduleProposals && nav.name === 'Propostas') return false;
    return true;
  });

  const baseNavigation = user?.type === 'MASTER' ? dynamicMasterNavigation : 
                        (user?.type === 'SELLER' ? filteredSellerNavigation : 
                         (user?.type === 'AGENT' ? filteredAgentNavigation : []));

  const userAllowedModules = user?.allowed_modules;
  const dynamicNavigation = (user?.type === 'SELLER' && Array.isArray(userAllowedModules) && userAllowedModules.length > 0)
    ? baseNavigation.filter(nav => {
        if (nav.name === 'B2C' || nav.href.startsWith('/b2c-storefront')) return userAllowedModules.includes('b2c') || userAllowedModules.includes('products') || userAllowedModules.includes('orders');
        if (nav.name === 'Marketplace' || nav.name === 'Hub Marketplaces' || nav.name === 'Mercado Livre' || nav.href.startsWith('/mercadolivre') || nav.href.startsWith('/estantevirtual')) return userAllowedModules.includes('mercadolivre') || userAllowedModules.includes('estantevirtual') || userAllowedModules.includes('products') || userAllowedModules.includes('orders');
        if (nav.name === 'PDV' || nav.href.startsWith('/pdv')) return userAllowedModules.includes('pdv') || userAllowedModules.includes('pdv_horus_sync');
        if (nav.name === 'Busca Preço' || nav.href === '/product-search' || nav.name === 'Endereçamento' || nav.href === '/addressing') return userAllowedModules.includes('busca_preco') || userAllowedModules.includes('enderecamento');
        if (nav.name === 'Encomendas' || nav.href === '/encomendas') return userAllowedModules.includes('encomendas') || userAllowedModules.includes('orders');
        if (nav.name === 'Cafeteria' || nav.href.startsWith('/cafeteria')) return userAllowedModules.includes('cafeteria');
        if (nav.name === 'Produtos' || nav.href === '/products') return userAllowedModules.includes('products') || userAllowedModules.includes('b2c');
        if (nav.name === 'Pedidos' || nav.href === '/orders' || nav.name === 'Mesa de Pedidos' || nav.href === '/orders/intake') return userAllowedModules.includes('orders') || userAllowedModules.includes('order_intake');
        if (nav.name === 'Empresas' || nav.href === '/customers') return userAllowedModules.includes('customers') || userAllowedModules.includes('crm');
        if (nav.name === 'Serviços' || nav.href === '/services') return userAllowedModules.includes('services');
        if (nav.name === 'Financeiro' || nav.href === '/financial' || nav.name === 'Financeiro Cora' || nav.href.startsWith('/financial')) return userAllowedModules.includes('financial') || userAllowedModules.includes('cora');
        if (nav.name === 'Logística Horus' || nav.href.startsWith('/logistics')) return userAllowedModules.includes('logistics');
        if (nav.name === 'Bookinfo' || nav.href.startsWith('/bookinfo')) return userAllowedModules.includes('bookinfo');
        if (nav.name === 'Marketing' || nav.href === '/promotions') return userAllowedModules.includes('promotions') || userAllowedModules.includes('marketing');
        if (nav.name === 'Propostas' || nav.href === '/proposals') return userAllowedModules.includes('proposals');
        if (nav.name === 'Configurações' || nav.href === '/settings') return userAllowedModules.includes('settings');
        if (nav.name === 'Dropship' || nav.href.startsWith('/orders/dropship')) return userAllowedModules.includes('dropship');
        if (nav.name === 'Horus Direct' || nav.href.startsWith('/horus-direct') || nav.name === 'DBM' || nav.href.startsWith('/dbm')) return userAllowedModules.includes('horus_pedidos') || userAllowedModules.includes('horus_vindi_baixa') || userAllowedModules.includes('horus_conciliador_padrao') || userAllowedModules.includes('horus_analise_itens') || userAllowedModules.includes('horus_compras') || userAllowedModules.includes('horus_relatorios_dinamicos') || userAllowedModules.includes('horus_consignacao_fornecedores') || userAllowedModules.includes('horus_financeiro_dia') || userAllowedModules.includes('horus_financeiro_dia_baixar') || userAllowedModules.includes('horus_financeiro_dia_editar') || userAllowedModules.includes('horus_fechamento_eventos') || userAllowedModules.includes('horus_precificacao_pdv') || userAllowedModules.includes('horus_dashboard_vendas') || userAllowedModules.includes('horus_dashboard_consig_fornecedores') || userAllowedModules.includes('horus_dashboard_consig_clientes') || userAllowedModules.includes('horus_dashboard_consig_exposicao') || userAllowedModules.includes('horus_sql') || userAllowedModules.includes('dbm') || userAllowedModules.includes('logistics');
        if (nav.href.startsWith('/horus-api-docs')) return userAllowedModules.includes('horus_api_bridge') || userAllowedModules.includes('settings');
        if (nav.name === 'Assinaturas' || nav.href === '/subscriptions') return userAllowedModules.includes('subscriptions');
        if (nav.name === 'Notificações' || nav.href === '/notifications') return userAllowedModules.includes('notifications');
        if (nav.name === 'Autores' || nav.href === '/authors') return userAllowedModules.includes('authors') || userAllowedModules.includes('products');
        if (nav.name === 'Portal do Autor' || nav.href.startsWith('/portal-autor')) return userAllowedModules.includes('portal_autor') || userAllowedModules.includes('authors');
        if (nav.name === 'Inventário' || nav.href === '/inventory') return userAllowedModules.includes('inventory') || userAllowedModules.includes('logistics');
        if (nav.name === 'Políticas e Preços' || nav.href === '/commercial-policies') return userAllowedModules.includes('commercial') || userAllowedModules.includes('settings');
        if (nav.name === 'Vendedores/Rep' || nav.href === '/agents') return userAllowedModules.includes('agents') || userAllowedModules.includes('customers');
        if (nav.name === 'Editorial' || nav.href.startsWith('/editorial')) return userAllowedModules.includes('editorial');
        if (nav.name === 'Escolas & Eventos' || nav.href.startsWith('/schools')) return userAllowedModules.includes('schools');
        if (nav.name === 'Gerenc. Eventos' || nav.href.startsWith('/event-management')) return userAllowedModules.includes('event_management');
        if (nav.name === 'Consignação' || nav.href.includes('/consignment')) return userAllowedModules.includes('consignment');
        if (nav.name === 'Distribuidoras' || nav.href.includes('/distributors')) return userAllowedModules.includes('distributors');
        if (nav.name === 'Download SEFAZ' || nav.href.includes('/sefaz-download')) return userAllowedModules.includes('sefaz_download') || userAllowedModules.includes('settings');
        if (nav.name === 'Sites Hospedados' || nav.href.startsWith('/hosted-sites')) return userAllowedModules.includes('hosted_sites') || userAllowedModules.includes('marketing');
        return true;
      })
    : baseNavigation;

  const handleLogout = async () => {
    try {
      const tokenStr = getToken();
      if (tokenStr) {
        await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/logout`, {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${tokenStr}` }
        });
      }
    } catch(e) {}
    
    removeToken();
    router.push('/login');
    router.refresh();
  };

  const renderNavContent = (isMobile: boolean = false) => {
    const collapsed = !isMobile && isCollapsed;
    return (
      <div className="flex h-full flex-col justify-between">
        <div>
          <div className={cn(
            "flex items-center mb-5",
            collapsed ? "flex-col justify-center gap-2 px-0 py-2" : "justify-between px-2 py-3"
          )}>
            {!collapsed && (
              <Link 
                href={user?.initial_page && user.initial_page !== 'DEFAULT' ? (user.initial_page.startsWith('/') ? user.initial_page : `/${user.initial_page}`) : "/"} 
                onClick={() => isMobile && onCloseMobile?.()} 
                className="flex items-center gap-3 hover:opacity-80 transition-opacity min-w-0"
              >
                <div className="relative h-9 w-28 flex-shrink-0 flex items-center">
                  <img 
                    src="/images/cronuz-logo.png" 
                    alt="Cronuz Logo" 
                    className="object-contain w-full h-full cronuz-logo"
                  />
                  <img 
                    src="/images/logo-square-horus.png" 
                    alt="Horus Logo" 
                    className="object-contain w-full h-full hidden horus-logo"
                  />
                </div>
              </Link>
            )}

            {!isMobile && (
              <button
                type="button"
                onClick={handleToggleCollapse}
                className={cn(
                  "p-2 rounded-xl text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer",
                  collapsed && "mx-auto"
                )}
                title={collapsed ? "Expandir menu lateral" : "Recolher menu lateral (somente ícones)"}
              >
                {collapsed ? <PanelLeftOpen className="h-5 w-5" /> : <PanelLeftClose className="h-5 w-5" />}
              </button>
            )}

            {isMobile && (
              <button
                onClick={onCloseMobile}
                className="p-2 rounded-xl text-slate-500 hover:text-slate-800 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                title="Fechar Menu"
              >
                <LogOut className="h-5 w-5 rotate-180" />
              </button>
            )}
          </div>

          <nav className="space-y-1">
            {dynamicNavigation.map((item) => {
              const isActive = pathname === item.href || (item.subItems && item.subItems.some(sub => pathname === sub.href || (sub.href === '/products' && pathname.startsWith('/products/')))) || pathname.startsWith(item.href + '/') || (item.name === 'Hub Marketplaces' && pathname.startsWith('/estantevirtual'));
              const isOpen = openMenus[item.name];

              if (collapsed) {
                return (
                  <div
                    key={item.name}
                    className={cn("relative flex justify-center", item.name === 'Integradores' ? 'theme-horus:hidden' : '')}
                    onMouseEnter={(e) => openFlyout(item, e.currentTarget)}
                    onMouseLeave={scheduleCloseFlyout}
                  >
                    <Link
                      href={item.href}
                      title={item.name}
                      className={cn(
                        'relative flex h-10 w-10 items-center justify-center rounded-xl transition-all duration-200',
                        isActive
                          ? 'bg-slate-100 text-[var(--color-primary-base)] dark:bg-slate-800/90 dark:text-white shadow-sm'
                          : 'text-slate-500 hover:bg-slate-100/80 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/50 dark:hover:text-slate-100'
                      )}
                    >
                      <item.icon className={cn(
                        "h-5 w-5 transition-colors",
                        isActive ? "text-[var(--color-primary-base)]" : "text-slate-500 dark:text-slate-400"
                      )} />
                      {item.badge ? (
                        <span className="absolute -top-1 -right-1 bg-rose-500 text-white text-[9px] font-black h-4 min-w-[16px] px-1 rounded-full flex items-center justify-center shadow-sm">
                          {item.badge}
                        </span>
                      ) : null}
                      {isActive && (
                        <span className="absolute left-0 top-2.5 bottom-2.5 w-1 rounded-r-full bg-[var(--color-primary-base)]" />
                      )}
                    </Link>
                  </div>
                );
              }

              return (
                <div key={item.name} className={cn("space-y-1", item.name === 'Integradores' ? 'theme-horus:hidden' : '')}>
                  {item.subItems ? (
                     <button
                        onClick={() => toggleMenu(item.name)}
                        className={cn(
                          'w-full group flex items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-200',
                          (isActive || isOpen)
                            ? 'text-slate-900 dark:text-white' 
                            : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/50 dark:hover:text-slate-100'
                        )}
                     >
                        <div className="flex items-center gap-3">
                          <item.icon className={cn(
                            "h-5 w-5 transition-colors", 
                            (isActive || isOpen) ? "text-[var(--color-primary-base)]" : "text-slate-500 group-hover:text-slate-300"
                          )} />
                          {item.name}
                        </div>
                        <ChevronDown className={cn("h-4 w-4 transition-transform", isOpen && "rotate-180")} />
                     </button>
                  ) : (
                     <Link
                        href={item.href}
                        onClick={() => isMobile && onCloseMobile?.()}
                        className={cn(
                          'group flex items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-200',
                          isActive 
                            ? 'bg-slate-100 text-slate-900 dark:bg-slate-800/80 dark:text-white shadow-sm' 
                            : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/50 dark:hover:text-slate-100'
                        )}
                      >
                        <div className="flex items-center gap-3">
                          <item.icon className={cn(
                            "h-5 w-5 transition-colors", 
                            isActive ? "text-[var(--color-primary-base)]" : "text-slate-500 group-hover:text-slate-300"
                          )} />
                          {item.name}
                        </div>
                        <div className="flex items-center gap-2">
                          {item.badge ? (
                            <span className="bg-rose-500 text-white text-[10px] font-black px-2 py-0.5 rounded-full shadow-sm animate-pulse">
                              {item.badge}
                            </span>
                          ) : null}
                          {isActive && (
                            <motion.div 
                              layoutId="activeTabIndicator"
                              className="h-1.5 w-1.5 rounded-full bg-[var(--color-primary-base)]"
                            />
                          )}
                        </div>
                      </Link>
                  )}

                  <AnimatePresence>
                    {item.subItems && isOpen && (
                       <motion.div 
                         initial={{ opacity: 0, height: 0 }}
                         animate={{ opacity: 1, height: 'auto' }}
                         exit={{ opacity: 0, height: 0 }}
                         className="pl-11 pr-3 overflow-hidden space-y-0.5"
                       >
                          <div className="py-1">
                            {item.subItems.map(sub => {
                               const isSubActive = pathname === sub.href || (sub.href === '/products' && item.name === 'B2C' && pathname.startsWith('/products/'));
                               return (
                                 <Link
                                   key={sub.name}
                                   href={sub.href}
                                   onClick={() => isMobile && onCloseMobile?.()}
                                   className={cn(
                                     'block rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                                     isSubActive
                                       ? 'bg-slate-100 text-[var(--color-primary-base)] dark:bg-slate-800 dark:text-[var(--color-primary-base)]'
                                       : 'text-slate-500 hover:text-[var(--color-primary-base)] hover:bg-slate-50 dark:text-slate-400 dark:hover:text-[var(--color-primary-base)] dark:hover:bg-slate-800/50'
                                   )}
                                 >
                                   <div className="flex items-center gap-2">
                                       {sub.icon && <sub.icon className="w-4 h-4" />}
                                       {sub.name}
                                   </div>
                                 </Link>
                               )
                            })}
                          </div>
                       </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              );
            })}
          </nav>
        </div>

        {collapsed ? (
          <div className="space-y-2.5 pt-3 border-t border-slate-200 dark:border-slate-800/80 flex flex-col items-center">
            {user?.type === 'MASTER' && (
              <Link
                href="/companies"
                title={`Empresa Atual: ${user?.company_name || 'Sede Master'} (Trocar organização)`}
                className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-600 hover:text-[var(--color-primary-base)] dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 transition-colors"
              >
                <Building2 className="h-4 w-4" />
              </Link>
            )}
            <div
              title={`${user?.name || 'Usuário'} (${user?.email || ''}) — ${user?.company_name || ''}`}
              className="h-9 w-9 rounded-full bg-slate-100 flex items-center justify-center border border-slate-200 dark:bg-slate-800 dark:border-slate-700 select-none"
            >
              <span className="text-xs font-bold text-slate-600 dark:text-slate-300">
                {user?.name?.charAt(0)?.toUpperCase() || 'U'}
              </span>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sair do Sistema"
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-rose-500/20 bg-rose-500/10 text-rose-500 hover:bg-rose-500 hover:text-white transition-all duration-200 cursor-pointer"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        ) : (
          <div className="space-y-4 pt-4 border-t border-slate-200 dark:border-slate-800/80">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 relative overflow-hidden group hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900/50 dark:hover:border-slate-700 transition-colors">
              <div className="absolute inset-0 bg-gradient-to-br from-[var(--color-primary-base)]/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                {user?.type === 'MASTER' ? 'Empresa Atual' : 'Sua Organização'}
              </p>
              <p className="theme-horus:hidden text-sm font-semibold text-slate-800 dark:text-slate-200 truncate" title={user?.company_name || 'Empresa Vendedora'}>
                 {user?.company_name || (user?.type === 'MASTER' ? 'Sede Master Cronuz' : 'Empresa Vendedora')}
              </p>
              <p className="hidden theme-horus:block text-sm font-semibold text-slate-800 dark:text-slate-200 truncate" title={user?.company_name || 'Empresa Vendedora'}>
                 {user?.company_name || (user?.type === 'MASTER' ? 'Sede Parceiro' : 'Empresa Vendedora')}
              </p>
              {user?.type === 'MASTER' && (
                <Link 
                  href="/companies" 
                  onClick={() => isMobile && onCloseMobile?.()} 
                  className="text-xs text-[var(--color-primary-base)] mt-2 flex items-center gap-1 hover:text-[var(--color-primary-base)] transition-colors"
                >
                  Trocar organização <ChevronRight className="h-3 w-3" />
                </Link>
              )}
            </div>
            
            <div className="rounded-xl border border-slate-200 bg-white p-3 flex items-center gap-3 dark:border-slate-800/50 dark:bg-slate-900/30">
              <div className="h-8 w-8 rounded-full bg-slate-100 flex items-center justify-center shrink-0 border border-slate-200 dark:bg-slate-800 dark:border-slate-700">
                 <span className="text-xs font-bold text-slate-500 dark:text-slate-300">
                   {user?.name?.charAt(0)?.toUpperCase() || 'U'}
                 </span>
              </div>
              <div className="overflow-hidden">
                <p className="text-sm font-medium text-slate-900 truncate dark:text-white" title={user?.name}>{user?.name || 'Usuário'}</p>
                <p className="text-xs text-slate-500 truncate dark:text-slate-400" title={user?.email}>{user?.email}</p>
              </div>
            </div>

            <button  
              onClick={handleLogout}
              className="flex w-full justify-center items-center gap-2 rounded-xl border border-rose-500/20 bg-rose-500/10 px-4 py-3 text-sm font-semibold text-rose-500 hover:bg-rose-500 hover:text-white transition-all duration-200"
            >
              <LogOut className="h-4 w-4" />
              Sair do Sistema
            </button>
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      {/* Sidebar Desktop Fixa (Expandida w-64 ou Recolhida w-[68px]) */}
      <aside className={cn(
        "hidden md:flex h-screen flex-col border-r border-slate-200 bg-white/50 dark:border-slate-800 dark:bg-slate-950/50 backdrop-blur-xl transition-all duration-200 overflow-y-auto no-scrollbar shrink-0",
        isCollapsed ? "w-[68px] px-2 py-3" : "w-64 p-4"
      )}>
        {renderNavContent(false)}
      </aside>

      {/* Menu Flutuante / Tooltip quando a Sidebar está recolhida */}
      {isCollapsed && hoveredFlyout && (
        <div
          style={{ top: hoveredFlyout.top, left: 72 }}
          onMouseEnter={() => {
            if (flyoutCloseTimerRef.current) {
              clearTimeout(flyoutCloseTimerRef.current);
              flyoutCloseTimerRef.current = null;
            }
          }}
          onMouseLeave={scheduleCloseFlyout}
          className="hidden md:block fixed z-[100]"
        >
          {hoveredFlyout.item.subItems && hoveredFlyout.item.subItems.length > 0 ? (
            <div className="w-56 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xl p-2 space-y-1">
              <div className="px-2.5 py-1.5 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2">
                <hoveredFlyout.item.icon className="h-4 w-4 text-[var(--color-primary-base)] shrink-0" />
                <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                  {hoveredFlyout.item.name}
                </span>
              </div>
              <div className="space-y-0.5 pt-0.5">
                {hoveredFlyout.item.subItems.map((sub) => {
                  const isSubActive = pathname === sub.href || (sub.href === '/products' && hoveredFlyout.item.name === 'B2C' && pathname.startsWith('/products/'));
                  return (
                    <Link
                      key={sub.name}
                      href={sub.href}
                      onClick={() => setHoveredFlyout(null)}
                      className={cn(
                        'flex items-center gap-2 rounded-xl px-2.5 py-2 text-xs font-medium transition-colors',
                        isSubActive
                          ? 'bg-slate-100 text-[var(--color-primary-base)] dark:bg-slate-800 dark:text-[var(--color-primary-base)] font-semibold'
                          : 'text-slate-600 hover:text-[var(--color-primary-base)] hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800/60'
                      )}
                    >
                      {sub.icon && <sub.icon className="w-3.5 h-3.5 shrink-0" />}
                      <span className="truncate">{sub.name}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="px-3 py-1.5 rounded-xl bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900 text-xs font-semibold shadow-lg whitespace-nowrap pointer-events-none">
              {hoveredFlyout.item.name}
            </div>
          )}
        </div>
      )}

      {/* Drawer Sidebar Mobile Flutuante */}
      <AnimatePresence>
        {isMobileOpen && (
          <>
            <motion.div
              key="sidebar-mobile-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={onCloseMobile}
              className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-xs md:hidden"
            />
            <motion.div
              key="sidebar-mobile-drawer"
              initial={{ x: '-100%' }}
              animate={{ x: 0 }}
              exit={{ x: '-100%' }}
              transition={{ type: 'spring', damping: 25, stiffness: 220 }}
              className="fixed inset-y-0 left-0 z-50 w-72 h-full bg-white dark:bg-slate-950 border-r border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between overflow-y-auto md:hidden shadow-2xl"
            >
              {renderNavContent(true)}
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </>
  );
}

