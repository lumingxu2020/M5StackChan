// Native macOS bridge for original M5Stack StackChan Dance BLE service.
// Protocol reference: https://github.com/m5stack/StackChan/blob/main/app/lib/util/blue_util.dart (MIT).
import Foundation
import CoreBluetooth

let service = CBUUID(string:"e2e5e5e0-1234-5678-1234-56789abcdef0")
let ids = ["motion":CBUUID(string:"e2e5e5e1-1234-5678-1234-56789abcdef0"),
           "avatar":CBUUID(string:"e2e5e5e2-1234-5678-1234-56789abcdef0"),
           "rgb":CBUUID(string:"e2e5e5e4-1234-5678-1234-56789abcdef0")]
struct Frame: Decodable { let kind:String; let payload:String; let wait_ms:Int }
struct Command: Decodable { let mode:String; let target:String?; let frames:[Frame]? }

func packets(_ bytes: Data, _ maximum:Int) -> [Data]? {
    if bytes.count <= maximum { return [bytes] }
    let width = maximum - 10
    guard width > 0, bytes.count <= 4096 else { return nil }
    let count = (bytes.count + width - 1) / width
    return (0..<count).map { i in
        let total = bytes.count
        var data = Data([0xAA,0x55,0xC3,1,UInt8(i >> 8),UInt8(i & 255),
                         UInt8(count >> 8),UInt8(count & 255),UInt8(total >> 8),UInt8(total & 255)])
        data.append(bytes.subdata(in:i*width..<min(total,(i+1)*width)))
        return data
    }
}

final class Controller:NSObject,CBCentralManagerDelegate,CBPeripheralDelegate {
    let command:Command
    var central:CBCentralManager!
    var peripheral:CBPeripheral?
    var devices:[String:[String:Any]] = [:]
    var characteristics:[String:CBCharacteristic] = [:]
    var frames:[Frame] = []
    var frameIndex = 0, packetIndex = 0
    var outgoing:[Data] = []
    var finished = false, started = false
    var sent = 0
    init(_ c:Command) { command=c; super.init(); central=CBCentralManager(delegate:self,queue:.main) }
    func finish(_ result:[String:Any]) {
        guard !finished else { return }; finished=true
        central.stopScan()
        if let p=peripheral { central.cancelPeripheralConnection(p) }
        let data=(try? JSONSerialization.data(withJSONObject:result,options:[.sortedKeys])) ?? Data("{}".utf8)
        print(String(decoding:data,as:UTF8.self)); fflush(stdout)
        exit(0)
    }
    func fail(_ why:String) { finish(["ok":false,"error":why,"writes":sent]) }
    func centralManagerDidUpdateState(_ c:CBCentralManager) {
        switch c.state {
        case .poweredOn:
            if started {return}; started=true
            c.scanForPeripherals(withServices:[service],options:[CBCentralManagerScanOptionAllowDuplicatesKey:false])
            DispatchQueue.main.asyncAfter(deadline:.now()+5) { [weak self] in
                guard let s=self,!s.finished else{return}
                if s.command.mode=="scan" {
                    s.finish(["ok":true,"devices":Array(s.devices.values)])
                } else if s.peripheral==nil {s.fail("未找到指定机器人，请进入原厂 Dance 模式并靠近 Mac mini。")}
            }
        case .unauthorized: fail("macOS 蓝牙权限未授权。请在系统设置→隐私与安全性→蓝牙允许 StackChan BLE。")
        case .poweredOff: fail("Mac mini 的蓝牙已关闭。")
        case .unsupported: fail("此 Mac 不支持蓝牙低功耗。")
        case .resetting,.unknown: break
        @unknown default: fail("蓝牙状态不可用。")
        }
    }
    func centralManager(_ c:CBCentralManager,didDiscover p:CBPeripheral,advertisementData a:[String:Any],rssi RSSI:NSNumber){
        let id=p.identifier.uuidString
        let name=(a[CBAdvertisementDataLocalNameKey] as? String) ?? p.name ?? "StackChan"
        devices[id]=["id":id,"name":name,"rssi":RSSI.intValue]
        guard command.mode != "scan", id.caseInsensitiveCompare(command.target ?? "") == .orderedSame, peripheral==nil else{return}
        peripheral=p; c.stopScan(); p.delegate=self; c.connect(p)
    }
    func centralManager(_ c:CBCentralManager,didConnect p:CBPeripheral){p.discoverServices([service])}
    func centralManager(_ c:CBCentralManager,didFailToConnect p:CBPeripheral,error:Error?){fail("蓝牙连接失败，可能已被官方 App 占用。")}
    func centralManager(_ c:CBCentralManager,didDisconnectPeripheral p:CBPeripheral,error:Error?){if !finished {fail("机器人蓝牙连接已断开。")}}
    func peripheral(_ p:CBPeripheral,didDiscoverServices error:Error?){
        guard error==nil, let svc=p.services?.first(where:{$0.uuid==service}) else{fail("没有发现原厂 Dance 服务。");return}
        p.discoverCharacteristics(Array(ids.values),for:svc)
    }
    func peripheral(_ p:CBPeripheral,didDiscoverCharacteristicsFor s:CBService,error:Error?){
        guard error==nil else{fail("蓝牙控制特征发现失败。");return}
        for (k,u) in ids { if let ch=s.characteristics?.first(where:{$0.uuid==u && $0.properties.contains(.write)}) { characteristics[k]=ch } }
        guard characteristics.count==ids.count else{fail("固件未提供完整的动作、表情、灯光控制接口。");return}
        if command.mode=="probe" {finish(["ok":true,"capabilities":Array(characteristics.keys).sorted()]);return}
        frames=command.frames ?? []
        guard command.mode=="send",!frames.isEmpty,frames.count<=10 else{fail("无有效控制指令。");return}
        nextFrame()
    }
    func nextFrame(){
        guard !finished else{return}
        if frameIndex>=frames.count {finish(["ok":true,"writes":sent,"receipt":"gatt_write_acknowledged"]);return}
        let f=frames[frameIndex]
        guard let p=peripheral,characteristics[f.kind] != nil,
              let chunks=packets(Data(f.payload.utf8),p.maximumWriteValueLength(for:.withResponse)) else {fail("控制指令无法安全写入。");return}
        outgoing=chunks;packetIndex=0;sendPacket()
    }
    func sendPacket(){
        guard !finished,let p=peripheral,let ch=characteristics[frames[frameIndex].kind] else{return}
        p.writeValue(outgoing[packetIndex],for:ch,type:.withResponse)
    }
    func peripheral(_ p:CBPeripheral,didWriteValueFor ch:CBCharacteristic,error:Error?){
        guard !finished else{return}
        if error != nil {fail("机器人未确认蓝牙写入。");return}
        packetIndex += 1
        if packetIndex<outgoing.count {sendPacket();return}
        sent += 1
        let delay=max(0,min(1500,frames[frameIndex].wait_ms))
        frameIndex += 1
        DispatchQueue.main.asyncAfter(deadline:.now()+Double(delay)/1000){[weak self] in self?.nextFrame()}
    }
}

do {
    let raw=FileHandle.standardInput.readDataToEndOfFile()
    let command=try JSONDecoder().decode(Command.self,from:raw)
    guard ["scan","probe","send"].contains(command.mode) else{throw NSError(domain:"Invalid command",code:1)}
    let controller=Controller(command)
    DispatchQueue.main.asyncAfter(deadline:.now()+18){controller.fail("蓝牙操作超时，未继续发送指令。")}
    RunLoop.main.run(until:Date(timeIntervalSinceNow:19))
} catch {
    print("{\"ok\":false,\"error\":\"Invalid bridge command\"}")
}
