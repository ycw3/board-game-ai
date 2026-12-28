// Finds the address phones should use. Laptops often have several (VPNs, virtual machines), so likely Wi-Fi ones go first.
import os from 'node:os'

const VIRTUAL = /^(docker|br-|veth|virbr|vmnet|vboxnet|utun|tun|tap|wg|tailscale|zt|llw|awdl|bridge)|vEthernet|VirtualBox|VMware|WSL|Hyper-V/i
const HOME = /^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)/

export function addresses(interfaces = os.networkInterfaces()) {
  return Object.entries(interfaces)
    .flatMap(([name, list]) => (list ?? []).filter(a => a.family === 'IPv4' && !a.internal).map(a => ({
      address: a.address,
      score: (VIRTUAL.test(name) ? 0 : 4) + (HOME.test(a.address) ? 2 : 0) + (a.address.startsWith('169.254.') ? -8 : 0),
    })))
    .sort((a, b) => b.score - a.score)
    .map(a => a.address)
}
